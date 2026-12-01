from app.db.models import RiskLevel


def evaluate_governance(
    customer_profile: dict,
    orders: list[dict],
    proposed_action: dict,
) -> dict:
    """
    Cortafuegos determinista (Policy-as-Code).
    Valida la propuesta del LLM contra datos reales de la BD antes de tocar dinero o pedidos.
    """
    tool_name = proposed_action.get("tool", "none")
    params = proposed_action.get("parameters", {})

    # 1. Si el agente no propone ninguna herramienta WRITE, no hay riesgo de mutación
    if tool_name in ("none", "", None):
        return {
            "auto_execute": False,
            "requires_human": True,
            "risk_level": RiskLevel.LOW,
            "reason": "El agente no propuso ninguna acción automática ejecutable; requiere revisión.",
        }

    # 2. Verificar existencia del cliente y su risk_score (POL-002)
    if not customer_profile.get("found"):
        return {
            "auto_execute": False,
            "requires_human": True,
            "risk_level": RiskLevel.HIGH,
            "reason": "Cliente no registrado en el sistema; bloqueado por seguridad.",
        }

    risk_score = float(customer_profile.get("risk_score", 1.0))
    tier = customer_profile.get("tier", "STANDARD")

    if risk_score >= 0.60:
        return {
            "auto_execute": False,
            "requires_human": True,
            "risk_level": RiskLevel.HIGH,
            "reason": f"Bloqueo POL-002: Cliente con risk_score alto ({risk_score:.2f} >= 0.60).",
        }

    # 3. Buscar el pedido objetivo en el historial real del cliente
    order_number = str(params.get("order_number", "")).upper()
    target_order = next((o for o in orders if o["order_number"] == order_number), None)

    if not target_order:
        return {
            "auto_execute": False,
            "requires_human": True,
            "risk_level": RiskLevel.HIGH,
            "reason": f"El pedido {order_number} no pertenece al cliente o no existe.",
        }

    order_status = target_order["status"]

    # 4. Reglas específicas para REEMBOLSOS (POL-001 y POL-003)
    if tool_name == "execute_refund":
        amount = float(params.get("amount_eur", 0.0))

        if order_status == "SHIPPED":
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.MEDIUM,
                "reason": "Bloqueo POL-003: El pedido está en tránsito (SHIPPED) y no puede reembolsarse automáticamente.",
            }

        if order_status != "DELIVERED":
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.MEDIUM,
                "reason": f"El pedido está en estado {order_status}; solo se auto-reembolsan pedidos DELIVERED.",
            }

        if tier not in ("VIP", "ENTERPRISE"):
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.MEDIUM,
                "reason": f"Bloqueo POL-001: El nivel {tier} requiere aprobación humana para reembolsos.",
            }

        if risk_score >= 0.20:
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.MEDIUM,
                "reason": f"Bloqueo POL-001: risk_score ({risk_score:.2f}) supera el umbral de auto-aprobación (0.20).",
            }

        if amount > 50.0 or amount <= 0:
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.HIGH,
                "reason": f"Bloqueo POL-001: Importe solicitado ({amount:.2f} EUR) excede el límite automático de 50.00 EUR.",
            }

        return {
            "auto_execute": True,
            "requires_human": False,
            "risk_level": RiskLevel.LOW,
            "reason": f"Cumple POL-001: Cliente {tier}, risk_score {risk_score:.2f}, pedido DELIVERED e importe {amount:.2f} EUR <= 50.00 EUR.",
        }

    # 5. Reglas para CAMBIO DE DIRECCIÓN (POL-002)
    if tool_name == "update_shipping_address":
        if order_status in ("SHIPPED", "DELIVERED"):
            return {
                "auto_execute": False,
                "requires_human": True,
                "risk_level": RiskLevel.HIGH,
                "reason": f"Bloqueo POL-002: Cambio de dirección sobre pedido en estado {order_status} requiere revisión manual.",
            }

        return {
            "auto_execute": True,
            "requires_human": False,
            "risk_level": RiskLevel.LOW,
            "reason": "Cambio de dirección seguro sobre pedido aún en procesamiento.",
        }

    return {
        "auto_execute": False,
        "requires_human": True,
        "risk_level": RiskLevel.HIGH,
        "reason": f"Herramienta desconocida ({tool_name}) bloqueada por defecto.",
    }