import csv
import io

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.orchestrator import process_incident
from app.core.security import portal_rate_limiter, require_roles
from app.db.models import (
    AgentAuditLog,
    Customer,
    Incident,
    IncidentStatus,
    Order,
    OrderStatus,
    PolicyDocument,
    User,
    UserRole,
)
from app.db.session import get_db
from app.services import rag

router = APIRouter(prefix="/operations", tags=["Consola SaaS y Portal"])


class PolicyCreateRequest(BaseModel):
    title: str
    category: str
    content: str


class PortalTicketRequest(BaseModel):
    customer_email: EmailStr
    subject: str
    raw_message: str


@router.get("/erp")
async def get_erp_snapshot(db: AsyncSession = Depends(get_db)):
    customers_res = await db.execute(select(Customer).order_by(Customer.id))
    orders_res = await db.execute(select(Order).order_by(Order.id))

    customers = customers_res.scalars().all()
    orders = orders_res.scalars().all()
    customer_map = {c.id: {"full_name": c.full_name, "email": c.email} for c in customers}

    return {
        "customers": [
            {
                "id": c.id,
                "full_name": c.full_name,
                "email": c.email,
                "tier": c.tier.value if hasattr(c.tier, "value") else str(c.tier),
                "risk_score": float(c.risk_score),
            }
            for c in customers
        ],
        "orders": [
            {
                "id": o.id,
                "customer_id": o.customer_id,
                "customer_name": customer_map.get(o.customer_id, {}).get("full_name", "Desconocido"),
                "customer_email": customer_map.get(o.customer_id, {}).get("email", ""),
                "order_number": o.order_number,
                "status": o.status.value if hasattr(o.status, "value") else str(o.status),
                "total_amount": float(o.total_amount),
                "items_summary": o.items_summary,
                "shipping_address": o.shipping_address,
            }
            for o in orders
        ],
    }


@router.post("/reset-demo")
async def reset_demo_orders(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_roles(UserRole.ADMIN)),
):
    orders_res = await db.execute(select(Order))
    for order in orders_res.scalars().all():
        if order.order_number in ("ORD-2026-1001", "ORD-2026-2005"):
            order.status = OrderStatus.DELIVERED
        elif order.order_number == "ORD-2026-1002":
            order.status = OrderStatus.SHIPPED
            order.shipping_address = "Calle de Alcalá 120, 28009 Madrid"
    await db.commit()
    return {"status": "ok", "message": "Pedidos de demostración restaurados."}


@router.get("/policies")
async def list_policies(db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(PolicyDocument).order_by(PolicyDocument.id))
    policies = res.scalars().all()
    return [
        {
            "id": p.id,
            "title": p.title,
            "category": p.category,
            "content": p.content,
        }
        for p in policies
    ]


@router.post("/policies")
async def create_policy(
    payload: PolicyCreateRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_roles(UserRole.ADMIN)),
):
    embed_fn = getattr(rag, "_get_embedding", None) or getattr(rag, "_fallback_embedding", None)
    text_to_embed = f"{payload.title}. {payload.content}"
    vector = await embed_fn(text_to_embed) if embed_fn else [0.0] * 768

    policy = PolicyDocument(
        title=payload.title.strip(),
        category=payload.category.strip().upper(),
        content=payload.content.strip(),
        embedding=vector,
    )
    db.add(policy)
    await db.commit()
    await db.refresh(policy)
    return {
        "id": policy.id,
        "title": policy.title,
        "category": policy.category,
        "content": policy.content,
    }



@router.post("/policies/reindex")
async def reindex_policies_endpoint(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_roles(UserRole.ADMIN)),
):
    return await rag.reindex_all_policies(db)


@router.get("/metrics")
async def get_finops_metrics(db: AsyncSession = Depends(get_db)):
    inc_res = await db.execute(select(Incident))
    logs_res = await db.execute(select(AgentAuditLog))

    incidents = inc_res.scalars().all()
    logs = logs_res.scalars().all()

    total_incidents = len(incidents)
    auto_executed = sum(1 for i in incidents if i.status == IncidentStatus.AUTO_EXECUTED)
    approved_executed = sum(1 for i in incidents if i.status == IncidentStatus.APPROVED_EXECUTED)
    awaiting = sum(1 for i in incidents if i.status == IncidentStatus.AWAITING_APPROVAL)
    rejected = sum(1 for i in incidents if i.status == IncidentStatus.REJECTED)

    automation_rate = round((auto_executed / total_incidents) * 100, 1) if total_incidents else 0.0
    estimated_savings_eur = round(auto_executed * 4.50, 2)

    risk_breakdown = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
    for i in incidents:
        if i.risk_level:
            key = i.risk_level.value
            risk_breakdown[key] = risk_breakdown.get(key, 0) + 1

    total_tokens_in = sum(l.tokens_input or 0 for l in logs)
    total_tokens_out = sum(l.tokens_output or 0 for l in logs)
    total_cost_usd = sum(float(l.estimated_cost_usd or 0) for l in logs)

    llm_logs = [l for l in logs if l.node_name == "llm_reasoning"]
    avg_llm_latency = round(sum(l.latency_ms or 0 for l in llm_logs) / len(llm_logs)) if llm_logs else 0

    models_breakdown: dict[str, int] = {}
    for l in llm_logs:
        model = l.model_used or "desconocido"
        models_breakdown[model] = models_breakdown.get(model, 0) + 1

    return {
        "total_incidents": total_incidents,
        "auto_executed": auto_executed,
        "approved_executed": approved_executed,
        "awaiting_approval": awaiting,
        "rejected": rejected,
        "automation_rate_pct": automation_rate,
        "estimated_savings_eur": estimated_savings_eur,
        "risk_breakdown": risk_breakdown,
        "total_tokens_in": total_tokens_in,
        "total_tokens_out": total_tokens_out,
        "total_cost_usd": round(total_cost_usd, 6),
        "avg_llm_latency_ms": avg_llm_latency,
        "models_breakdown": models_breakdown,
    }


@router.get("/audit-export")
async def export_audit_csv(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(require_roles(UserRole.ADMIN, UserRole.AUDITOR)),
):
    inc_res = await db.execute(select(Incident).order_by(Incident.id.asc()))
    incidents = inc_res.scalars().all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "incident_id",
            "created_at",
            "source",
            "customer_email",
            "subject",
            "status",
            "risk_level",
            "human_reviewer",
            "resolution_notes",
        ]
    )
    for inc in incidents:
        writer.writerow(
            [
                inc.id,
                inc.created_at.isoformat() if inc.created_at else "",
                inc.source,
                inc.customer_email,
                inc.subject,
                inc.status.value,
                inc.risk_level.value if inc.risk_level else "",
                inc.human_reviewer or "",
                inc.resolution_notes or "",
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="aegisops_audit_report.csv"'},
    )


@router.post("/portal-ticket", dependencies=[Depends(portal_rate_limiter)])
async def submit_portal_ticket(payload: PortalTicketRequest, db: AsyncSession = Depends(get_db)):
    incident = Incident(
        source="CUSTOMER_PORTAL",
        customer_email=str(payload.customer_email),
        subject=payload.subject.strip(),
        raw_message=payload.raw_message.strip(),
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
        "resolution_notes": processed.resolution_notes,
    }