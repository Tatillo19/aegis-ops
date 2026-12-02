from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.orchestrator import execute_mcp_write_tool, process_incident
from app.core.config import settings
from app.core.security import require_roles
from app.db.models import AgentAuditLog, Incident, IncidentStatus, User, UserRole
from app.db.session import get_db

router = APIRouter(prefix="/incidents", tags=["Incidencias y Gobernanza"])


class IncidentIngestRequest(BaseModel):
    customer_email: EmailStr
    subject: str
    raw_message: str
    source: str = "WEBHOOK"


class HumanDecisionRequest(BaseModel):
    reviewer: str | None = None
    notes: str | None = None


async def verify_webhook_secret(
    x_webhook_secret: str | None = Header(default=None, alias="X-Webhook-Secret"),
) -> None:
    if settings.INTERNAL_WEBHOOK_SECRET and x_webhook_secret != settings.INTERNAL_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cabecera X-Webhook-Secret inválida o ausente.",
        )


@router.post("/ingest", dependencies=[Depends(verify_webhook_secret)])
async def ingest_incident(payload: IncidentIngestRequest, db: AsyncSession = Depends(get_db)):
    incident = Incident(
        source=payload.source,
        customer_email=str(payload.customer_email),
        subject=payload.subject,
        raw_message=payload.raw_message,
        status=IncidentStatus.RECEIVED,
    )
    db.add(incident)
    await db.commit()
    await db.refresh(incident)

    processed = await process_incident(db, incident)
    return {
        "incident_id": processed.id,
        "status": processed.status.value,
        "risk_level": processed.risk_level.value if processed.risk_level else None,
        "proposed_action": processed.proposed_action,
        "agent_reasoning": processed.agent_reasoning,
        "resolution_notes": processed.resolution_notes,
    }


@router.get("")
async def list_incidents(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Incident).order_by(Incident.created_at.desc()))
    incidents = result.scalars().all()
    return [
        {
            "id": i.id,
            "source": i.source,
            "customer_email": i.customer_email,
            "subject": i.subject,
            "status": i.status.value,
            "risk_level": i.risk_level.value if i.risk_level else None,
            "created_at": i.created_at.isoformat() if i.created_at else None,
        }
        for i in incidents
    ]


@router.get("/{incident_id}")
async def get_incident_detail(incident_id: int, db: AsyncSession = Depends(get_db)):
    stmt = select(Incident).where(Incident.id == incident_id).options(selectinload(Incident.audit_logs))
    result = await db.execute(stmt)
    incident = result.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada.")

    ordered_logs = sorted(incident.audit_logs, key=lambda l: l.step_number)
    return {
        "id": incident.id,
        "source": incident.source,
        "customer_email": incident.customer_email,
        "subject": incident.subject,
        "raw_message": incident.raw_message,
        "status": incident.status.value,
        "risk_level": incident.risk_level.value if incident.risk_level else None,
        "proposed_action": incident.proposed_action,
        "agent_reasoning": incident.agent_reasoning,
        "human_reviewer": incident.human_reviewer,
        "resolution_notes": incident.resolution_notes,
        "created_at": incident.created_at.isoformat() if incident.created_at else None,
        "audit_logs": [
            {
                "step": l.step_number,
                "node": l.node_name,
                "tool": l.tool_used,
                "model": l.model_used,
                "input": l.input_payload,
                "output": l.output_payload,
                "tokens_in": l.tokens_input,
                "tokens_out": l.tokens_output,
                "cost_usd": float(l.estimated_cost_usd) if l.estimated_cost_usd is not None else 0.0,
                "latency_ms": l.latency_ms,
            }
            for l in ordered_logs
        ],
    }


@router.post("/{incident_id}/approve")
async def approve_incident(
    incident_id: int,
    decision: HumanDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.SUPERVISOR)),
):
    incident = await db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada.")
    if incident.status != IncidentStatus.AWAITING_APPROVAL:
        raise HTTPException(status_code=400, detail="La incidencia no está pendiente de aprobación.")

    exec_result = await execute_mcp_write_tool(db, incident)
    reviewer_identity = f"{current_user.full_name} ({current_user.role.value})"

    incident.status = IncidentStatus.APPROVED_EXECUTED
    incident.human_reviewer = reviewer_identity
    incident.resolution_notes = decision.notes or f"Aprobado por {reviewer_identity}. {exec_result}"

    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=99,
            node_name="human_approval",
            input_payload={"reviewer": reviewer_identity, "notes": decision.notes},
            output_payload={"execution_result": exec_result},
            latency_ms=0,
        )
    )
    await db.commit()
    return {"incident_id": incident.id, "status": incident.status.value, "result": exec_result}


@router.post("/{incident_id}/reject")
async def reject_incident(
    incident_id: int,
    decision: HumanDecisionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_roles(UserRole.ADMIN, UserRole.SUPERVISOR)),
):
    incident = await db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada.")
    if incident.status != IncidentStatus.AWAITING_APPROVAL:
        raise HTTPException(status_code=400, detail="La incidencia no está pendiente de aprobación.")

    reviewer_identity = f"{current_user.full_name} ({current_user.role.value})"
    incident.status = IncidentStatus.REJECTED
    incident.human_reviewer = reviewer_identity
    incident.resolution_notes = decision.notes or f"Rechazado manualmente por {reviewer_identity}."

    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=99,
            node_name="human_rejection",
            input_payload={"reviewer": reviewer_identity, "notes": decision.notes},
            output_payload={"rejected": True},
            latency_ms=0,
        )
    )
    await db.commit()
    return {"incident_id": incident.id, "status": incident.status.value}