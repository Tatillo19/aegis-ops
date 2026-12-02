from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.orchestrator import execute_mcp_write_tool, process_incident
from app.core.config import settings
from app.db.models import AgentAuditLog, Incident, IncidentStatus
from app.db.session import get_db

router = APIRouter(prefix="/incidents", tags=["Incidencias y Gobernanza"])


class IncidentIngestRequest(BaseModel):
    customer_email: EmailStr
    subject: str
    raw_message: str
    source: str = "WEBHOOK"


class HumanDecisionRequest(BaseModel):
    reviewer: str = "Supervisor Operaciones"
    notes: str = ""


def verify_webhook_secret(x_webhook_secret: str | None = Header(default=None)):
    expected = getattr(settings, "INTERNAL_WEBHOOK_SECRET", "")
    if expected and x_webhook_secret != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Cabecera X-Webhook-Secret inválida o ausente.",
        )


@router.post("/ingest", dependencies=[Depends(verify_webhook_secret)])
async def ingest_incident(payload: IncidentIngestRequest, db: AsyncSession = Depends(get_db)):
    incident = Incident(
        source=payload.source,
        customer_email=payload.customer_email.lower(),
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
            "id": inc.id,
            "customer_email": inc.customer_email,
            "subject": inc.subject,
            "status": inc.status.value,
            "risk_level": inc.risk_level.value if inc.risk_level else None,
            "proposed_action": inc.proposed_action,
            "created_at": inc.created_at,
        }
        for inc in incidents
    ]


@router.get("/{incident_id}")
async def get_incident_detail(incident_id: int, db: AsyncSession = Depends(get_db)):
    stmt = (
        select(Incident)
        .where(Incident.id == incident_id)
        .options(selectinload(Incident.audit_logs))
    )
    incident = (await db.execute(stmt)).scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada")

    logs = sorted(incident.audit_logs, key=lambda x: x.step_number)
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
        "audit_logs": [
            {
                "step": l.step_number,
                "node": l.node_name,
                "model": l.model_used,
                "tool": l.tool_called,
                "input": l.tool_input,
                "output": l.tool_output,
                "tokens_in": l.tokens_input,
                "tokens_out": l.tokens_output,
                "cost_usd": float(l.estimated_cost_usd),
                "latency_ms": l.latency_ms,
            }
            for l in logs
        ],
    }


@router.post("/{incident_id}/approve")
async def approve_incident(
    incident_id: int,
    decision: HumanDecisionRequest,
    db: AsyncSession = Depends(get_db),
):
    incident = await db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada")
    if incident.status != IncidentStatus.AWAITING_APPROVAL:
        raise HTTPException(status_code=400, detail=f"La incidencia está en estado {incident.status.value}")

    exec_result = await execute_mcp_write_tool(incident.proposed_action or {})
    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=99,
            node_name="human_approved_execution",
            tool_called=(incident.proposed_action or {}).get("tool"),
            tool_input=(incident.proposed_action or {}).get("parameters"),
            tool_output=exec_result,
        )
    )
    incident.status = IncidentStatus.APPROVED_EXECUTED
    incident.human_reviewer = decision.reviewer
    incident.resolution_notes = f"{decision.notes} | Resultado MCP: {exec_result}".strip(" |")
    await db.commit()
    return {"incident_id": incident.id, "status": incident.status.value, "execution": exec_result}


@router.post("/{incident_id}/reject")
async def reject_incident(
    incident_id: int,
    decision: HumanDecisionRequest,
    db: AsyncSession = Depends(get_db),
):
    incident = await db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incidencia no encontrada")
    if incident.status != IncidentStatus.AWAITING_APPROVAL:
        raise HTTPException(status_code=400, detail=f"La incidencia está en estado {incident.status.value}")

    incident.status = IncidentStatus.REJECTED
    incident.human_reviewer = decision.reviewer
    incident.resolution_notes = decision.notes or "Rechazado manualmente por el supervisor."
    await db.commit()
    return {"incident_id": incident.id, "status": incident.status.value}