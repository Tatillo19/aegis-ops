import json
import time
from decimal import Decimal

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.governance import evaluate_governance
from app.core.config import settings
from app.db.models import AgentAuditLog, Incident, IncidentStatus
from app.mcp_server import tools
from app.services.alerts import dispatch_security_alert

SYSTEM_PROMPT = """Eres el agente autónomo de operaciones de AegisOps.
Analiza la incidencia del cliente junto con su perfil, historial de pedidos y políticas internas recuperadas por RAG.

Debes responder ÚNICAMENTE con un objeto JSON válido con esta estructura exacta:
{
  "reasoning": "Explicación clara en español citando las políticas aplicables (ej. POL-001, POL-002) y los datos del pedido",
  "proposed_action": {
    "tool": "execute_refund | update_shipping_address | none",
    "parameters": {}
  }
}

Reglas para 'parameters':
- Si tool es "execute_refund": {"order_number": "ORD-...", "amount_eur": 24.90, "reason": "motivo breve"}
- Si tool es "update_shipping_address": {"order_number": "ORD-...", "new_address": "nueva dirección"}
- Si tool es "none": {}

No inventes números de pedido ni importes que no aparezcan en el historial del cliente."""


def _extract_json(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        cleaned = cleaned.removesuffix("```")
    return json.loads(cleaned.strip())


async def _get_active_groq_model(client: httpx.AsyncClient, headers: dict) -> str | None:
    """Consulta el catálogo activo de Groq y selecciona un modelo conversacional disponible."""
    try:
        resp = await client.get("https://api.groq.com/openai/v1/models", headers=headers)
        resp.raise_for_status()
        models = [m["id"] for m in resp.json().get("data", []) if m.get("id")]
        excluded = ("whisper", "guard", "tts", "embed", "orpheus", "playai")
        chat_models = [m for m in models if not any(ex in m.lower() for ex in excluded)]
        for preferred in ("gpt-oss-120b", "llama-4", "qwen", "llama-3.1-8b"):
            for m in chat_models:
                if preferred in m.lower():
                    return m
        return chat_models[0] if chat_models else None
    except Exception:
        return None


async def _call_llm_reasoner(context_payload: dict) -> dict:
    """Llama a Gemini y hace fallback automático al catálogo activo de Groq."""
    user_prompt = json.dumps(context_payload, ensure_ascii=False, indent=2)
    gemini_key = getattr(settings, "GEMINI_API_KEY", "")
    groq_key = getattr(settings, "GROQ_API_KEY", "")

    # 1. Intento principal: Gemini
    if gemini_key:
        for gemini_model in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
            t0 = time.perf_counter()
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{gemini_model}:generateContent?key={gemini_key}"
            )
            payload = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": 0.1,
                    "responseMimeType": "application/json",
                },
            }
            try:
                async with httpx.AsyncClient(timeout=25.0) as client:
                    resp = await client.post(url, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    text = data["candidates"][0]["content"]["parts"][0]["text"]
                    usage = data.get("usageMetadata", {})
                    in_tok = int(usage.get("promptTokenCount", 0))
                    out_tok = int(usage.get("candidatesTokenCount", 0))
                    cost = (in_tok * 0.00000015) + (out_tok * 0.00000060)
                    return {
                        "parsed": _extract_json(text),
                        "model_used": gemini_model,
                        "tokens_input": in_tok,
                        "tokens_output": out_tok,
                        "cost_usd": round(cost, 6),
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                    }
            except Exception as exc:
                print(f"[LLM Warning] Gemini ({gemini_model}) no disponible: {exc}")

    # 2. Fallback automático: Groq (descubre dinámicamente el modelo activo)
    if groq_key:
        t0 = time.perf_counter()
        headers = {"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=25.0) as client:
                active_model = await _get_active_groq_model(client, headers)
                if active_model:
                    payload = {
                        "model": active_model,
                        "temperature": 0.1,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    resp = await client.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    text = data["choices"][0]["message"]["content"]
                    usage = data.get("usage", {})
                    in_tok = int(usage.get("prompt_tokens", 0))
                    out_tok = int(usage.get("completion_tokens", 0))
                    cost = (in_tok * 0.00000059) + (out_tok * 0.00000079)
                    return {
                        "parsed": _extract_json(text),
                        "model_used": f"groq/{active_model}",
                        "tokens_input": in_tok,
                        "tokens_output": out_tok,
                        "cost_usd": round(cost, 6),
                        "latency_ms": int((time.perf_counter() - t0) * 1000),
                    }
        except Exception as exc:
            print(f"[LLM Warning] Groq no disponible: {exc}")

    # 3. Respaldo determinista si ambos proveedores fallan
    return {
        "parsed": {
            "reasoning": "Modo contingencia sin conexión LLM: escalando incidencia para revisión humana.",
            "proposed_action": {"tool": "none", "parameters": {}},
        },
        "model_used": "deterministic-fallback",
        "tokens_input": 0,
        "tokens_output": 0,
        "cost_usd": 0.0,
        "latency_ms": 1,
    }


async def process_incident(db: AsyncSession, incident: Incident) -> Incident:
    """Orquesta investigación MCP, razonamiento LLM, gobernanza y ejecución segura."""
    incident.status = IncidentStatus.INVESTIGATING
    await db.commit()
    step = 1

    # PASO 1: MCP READ - Perfil del cliente
    t0 = time.perf_counter()
    profile = await tools.get_customer_profile(incident.customer_email)
    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=step,
            node_name="mcp_read_customer",
            tool_called="get_customer_profile",
            tool_input={"email": incident.customer_email},
            tool_output=profile,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    )
    step += 1

    # PASO 2: MCP READ - Pedidos del cliente
    t0 = time.perf_counter()
    orders_data = await tools.get_customer_orders(incident.customer_email)
    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=step,
            node_name="mcp_read_orders",
            tool_called="get_customer_orders",
            tool_input={"email": incident.customer_email},
            tool_output=orders_data,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    )
    step += 1

    # PASO 3: MCP READ - Políticas internas (RAG pgvector)
    t0 = time.perf_counter()
    rag_query = f"{incident.subject}: {incident.raw_message}"
    policies_data = await tools.search_company_policies(rag_query)
    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=step,
            node_name="mcp_read_policies_rag",
            tool_called="search_company_policies",
            tool_input={"query": rag_query},
            tool_output=policies_data,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    )
    step += 1

    # PASO 4: Razonamiento del Agente LLM
    llm_result = await _call_llm_reasoner(
        {
            "incident": {
                "subject": incident.subject,
                "message": incident.raw_message,
                "customer_email": incident.customer_email,
            },
            "customer_profile": profile,
            "customer_orders": orders_data.get("orders", []),
            "applicable_policies": policies_data.get("policies", []),
        }
    )
    parsed = llm_result["parsed"]
    proposed_action = parsed.get("proposed_action", {"tool": "none", "parameters": {}})
    reasoning = parsed.get("reasoning", "")

    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=step,
            node_name="llm_reasoning",
            model_used=llm_result["model_used"],
            tool_output=parsed,
            tokens_input=llm_result["tokens_input"],
            tokens_output=llm_result["tokens_output"],
            estimated_cost_usd=Decimal(str(llm_result["cost_usd"])),
            latency_ms=llm_result["latency_ms"],
        )
    )
    step += 1

    # PASO 5: Cortafuegos de Gobernanza
    t0 = time.perf_counter()
    gov = evaluate_governance(
        customer_profile=profile,
        orders=orders_data.get("orders", []),
        proposed_action=proposed_action,
    )
    db.add(
        AgentAuditLog(
            incident_id=incident.id,
            step_number=step,
            node_name="governance_firewall",
            tool_input=proposed_action,
            tool_output={
                "auto_execute": gov["auto_execute"],
                "risk_level": gov["risk_level"].value,
                "reason": gov["reason"],
            },
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
    )
    step += 1

    incident.risk_level = gov["risk_level"]
    incident.proposed_action = proposed_action
    incident.agent_reasoning = f"{reasoning}\n\n[Gobernanza]: {gov['reason']}"

    # PASO 6: Ejecución automática (si es segura) o bloqueo Human-in-the-Loop
    if gov["auto_execute"]:
        exec_res = await execute_mcp_write_tool(proposed_action)
        db.add(
            AgentAuditLog(
                incident_id=incident.id,
                step_number=step,
                node_name="mcp_write_auto_execution",
                tool_called=proposed_action.get("tool"),
                tool_input=proposed_action.get("parameters"),
                tool_output=exec_res,
                latency_ms=5,
            )
        )
        incident.status = IncidentStatus.AUTO_EXECUTED
        incident.resolution_notes = f"Ejecutado automáticamente: {exec_res}"
    else:
        incident.status = IncidentStatus.AWAITING_APPROVAL

    await db.commit()
    await db.refresh(incident)
    if incident.risk_level == RiskLevel.HIGH:
        await dispatch_security_alert(incident)
    return incident


async def execute_mcp_write_tool(proposed_action: dict) -> dict:
    """Ejecuta la herramienta MCP de escritura tras pasar gobernanza o aprobación humana."""
    tool_name = proposed_action.get("tool")
    params = proposed_action.get("parameters", {})

    if tool_name == "execute_refund":
        return await tools.execute_refund(
            order_number=str(params.get("order_number", "")),
            amount_eur=float(params.get("amount_eur", 0.0)),
            reason=str(params.get("reason", "Reembolso aprobado en AegisOps")),
        )

    if tool_name == "update_shipping_address":
        return await tools.update_shipping_address(
            order_number=str(params.get("order_number", "")),
            new_address=str(params.get("new_address", "")),
        )

    return {"success": False, "message": "No hay herramienta de escritura configurada para esta acción."}