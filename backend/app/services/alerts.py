import logging
from datetime import UTC, datetime

import httpx

from app.core.config import settings
from app.db.models import Incident

logger = logging.getLogger(__name__)


async def dispatch_security_alert(incident: Incident) -> bool:
    """Env?a una alerta externa (n8n/Telegram/Slack) cuando se detecta un incidente de riesgo HIGH."""
    webhook_url = settings.ALERT_WEBHOOK_URL.strip()
    if not webhook_url:
        logger.info(
            "Alerta de seguridad HIGH registrada localmente (Ticket #%s ? %s) sin ALERT_WEBHOOK_URL externo.",
            incident.id,
            incident.customer_email,
        )
        return False

    payload = {
        "event": "AEGIS_HIGH_RISK_ALERT",
        "timestamp": datetime.now(UTC).isoformat(),
        "incident_id": incident.id,
        "source": incident.source,
        "customer_email": incident.customer_email,
        "subject": incident.subject,
        "status": incident.status.value,
        "risk_level": incident.risk_level.value if incident.risk_level else "HIGH",
        "proposed_action": incident.proposed_action,
        "reasoning": incident.agent_reasoning,
    }

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
            return True
    except Exception as exc:
        logger.warning("No se pudo entregar la alerta externa para Ticket #%s: %s", incident.id, exc)
        return False
