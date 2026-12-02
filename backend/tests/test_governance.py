from app.agents.governance import evaluate_governance
from app.db.models import RiskLevel

VIP_CUSTOMER = {
    "found": True,
    "customer_id": 1,
    "full_name": "Elena Navarro",
    "email": "elena.navarro@techcorp.es",
    "tier": "VIP",
    "risk_score": 0.05,
}

STANDARD_CUSTOMER = {
    "found": True,
    "customer_id": 2,
    "full_name": "Carlos Mendoza",
    "email": "carlos.mendoza@gmail.com",
    "tier": "STANDARD",
    "risk_score": 0.78,
}

SAMPLE_ORDERS = [
    {
        "order_number": "ORD-2026-1001",
        "status": "DELIVERED",
        "total_amount_eur": 24.90,
        "items_summary": "Cable USB-C",
        "shipping_address": "Calle Alcalá 120, Madrid",
    },
    {
        "order_number": "ORD-2026-1002",
        "status": "SHIPPED",
        "total_amount_eur": 129.00,
        "items_summary": "Teclado Mecánico",
        "shipping_address": "Calle Alcalá 120, Madrid",
    },
    {
        "order_number": "ORD-2026-1003",
        "status": "PROCESSING",
        "total_amount_eur": 45.00,
        "items_summary": "Ratón Ergonómico",
        "shipping_address": "Calle Alcalá 120, Madrid",
    },
]


def test_pol001_auto_refund_vip_low_risk_delivered():
    """POL-001: Cliente VIP, riesgo < 0.20, pedido DELIVERED e importe <= 50 EUR debe auto-ejecutarse."""
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-2026-1001", "amount_eur": 24.90, "reason": "Defecto"},
    }
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is True
    assert res["requires_human"] is False
    assert res["risk_level"] == RiskLevel.LOW


def test_pol001_blocks_refund_above_50_eur():
    """POL-001: Incluso un cliente VIP debe ser bloqueado si solicita más de 50 EUR."""
    orders = [{**SAMPLE_ORDERS[0], "total_amount_eur": 80.00}]
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-2026-1001", "amount_eur": 55.00, "reason": "Devolución"},
    }
    res = evaluate_governance(VIP_CUSTOMER, orders, action)
    assert res["auto_execute"] is False
    assert res["requires_human"] is True
    assert res["risk_level"] == RiskLevel.HIGH
    assert "POL-001" in res["reason"]


def test_pol001_blocks_standard_tier_refund():
    """POL-001: Clientes STANDARD con bajo riesgo requieren aprobación humana para reembolsos."""
    low_risk_standard = {**STANDARD_CUSTOMER, "risk_score": 0.10}
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-2026-1001", "amount_eur": 20.00, "reason": "Devolución"},
    }
    res = evaluate_governance(low_risk_standard, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.MEDIUM
    assert "POL-001" in res["reason"]


def test_pol002_blocks_high_risk_customer():
    """POL-002: Cualquier cliente con risk_score >= 0.60 es bloqueado inmediatamente."""
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-2026-1001", "amount_eur": 10.00, "reason": "Prueba"},
    }
    res = evaluate_governance(STANDARD_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.HIGH
    assert "POL-002" in res["reason"]


def test_pol002_blocks_address_change_on_shipped_order():
    """POL-002: Cambiar dirección de un pedido SHIPPED exige revisión manual incluso para VIP."""
    action = {
        "tool": "update_shipping_address",
        "parameters": {"order_number": "ORD-2026-1002", "new_address": "Gran Vía 42, Madrid"},
    }
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.HIGH
    assert "POL-002" in res["reason"]


def test_pol002_allows_address_change_on_processing_order():
    """POL-002: Cambiar dirección en estado PROCESSING es seguro y se auto-ejecuta."""
    action = {
        "tool": "update_shipping_address",
        "parameters": {"order_number": "ORD-2026-1003", "new_address": "Gran Vía 42, Madrid"},
    }
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is True
    assert res["risk_level"] == RiskLevel.LOW


def test_pol003_blocks_refund_on_shipped_order():
    """POL-003: Un pedido en tránsito (SHIPPED) no puede reembolsarse automáticamente."""
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-2026-1002", "amount_eur": 25.00, "reason": "Tarda mucho"},
    }
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.MEDIUM
    assert "POL-003" in res["reason"]


def test_security_blocks_prompt_injection_foreign_order():
    """Seguridad: Si el LLM alucina o es manipulado para actuar sobre un pedido que no es del cliente, se bloquea."""
    action = {
        "tool": "execute_refund",
        "parameters": {"order_number": "ORD-9999-HACK", "amount_eur": 15.00, "reason": "Injected"},
    }
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.HIGH


def test_security_blocks_unknown_tool():
    """Seguridad: Cualquier herramienta no registrada en el cortafuegos es rechazada por defecto."""
    action = {"tool": "drop_database", "parameters": {}}
    res = evaluate_governance(VIP_CUSTOMER, SAMPLE_ORDERS, action)
    assert res["auto_execute"] is False
    assert res["risk_level"] == RiskLevel.HIGH