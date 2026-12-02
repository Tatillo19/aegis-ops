from decimal import Decimal

from sqlalchemy import select

from app.db.models import Customer, Order, OrderStatus
from app.db.session import AsyncSessionLocal
from app.services.rag import search_policies

# Registro de permisos: separa consulta segura de mutación crítica
TOOL_PERMISSIONS: dict[str, str] = {
    "get_customer_profile": "READ",
    "get_customer_orders": "READ",
    "search_company_policies": "READ",
    "execute_refund": "WRITE",
    "update_shipping_address": "WRITE",
}


async def get_customer_profile(email: str) -> dict:
    """Consulta el perfil, nivel (VIP/STANDARD) y puntuación de riesgo de un cliente."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Customer).where(Customer.email == email.strip().lower()))
        customer = result.scalar_one_or_none()
        if not customer:
            return {"found": False, "error": f"No existe ningún cliente con el correo {email}"}

        return {
            "found": True,
            "customer_id": customer.id,
            "full_name": customer.full_name,
            "email": customer.email,
            "tier": customer.tier.value,
            "risk_score": float(customer.risk_score),
        }


async def get_customer_orders(email: str) -> dict:
    """Obtiene el historial de pedidos de un cliente a partir de su correo electrónico."""
    async with AsyncSessionLocal() as db:
        cust_res = await db.execute(select(Customer).where(Customer.email == email.strip().lower()))
        customer = cust_res.scalar_one_or_none()
        if not customer:
            return {"found": False, "orders": [], "error": f"Cliente {email} no encontrado"}

        orders_res = await db.execute(
            select(Order).where(Order.customer_id == customer.id).order_by(Order.created_at.desc())
        )
        orders = orders_res.scalars().all()

        return {
            "found": True,
            "customer_email": customer.email,
            "orders": [
                {
                    "order_number": o.order_number,
                    "status": o.status.value,
                    "total_amount_eur": float(o.total_amount),
                    "items_summary": o.items_summary,
                    "shipping_address": o.shipping_address,
                }
                for o in orders
            ],
        }


async def search_company_policies(query: str) -> dict:
    """Busca las políticas internas aplicables mediante similitud semántica en pgvector."""
    async with AsyncSessionLocal() as db:
        matches = await search_policies(db, query=query, limit=2)
        return {"query": query, "policies": matches}


async def execute_refund(order_number: str, amount_eur: float, reason: str) -> dict:
    """[WRITE] Procesa el reembolso de un pedido y actualiza su estado a RETURNED."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Order).where(Order.order_number == order_number.strip().upper()))
        order = result.scalar_one_or_none()
        if not order:
            return {"success": False, "error": f"Pedido {order_number} no encontrado"}

        if Decimal(str(amount_eur)) > order.total_amount:
            return {
                "success": False,
                "error": f"El importe solicitado ({amount_eur} EUR) supera el total del pedido ({order.total_amount} EUR)",
            }

        previous_status = order.status.value
        order.status = OrderStatus.RETURNED
        await db.commit()

        return {
            "success": True,
            "action": "REFUND_EXECUTED",
            "order_number": order.order_number,
            "previous_status": previous_status,
            "new_status": order.status.value,
            "refunded_amount_eur": amount_eur,
            "reason": reason,
        }


async def update_shipping_address(order_number: str, new_address: str) -> dict:
    """[WRITE] Modifica la dirección de envío de un pedido si aún no ha sido entregado."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(Order).where(Order.order_number == order_number.strip().upper()))
        order = result.scalar_one_or_none()
        if not order:
            return {"success": False, "error": f"Pedido {order_number} no encontrado"}

        if order.status == OrderStatus.DELIVERED:
            return {"success": False, "error": "No se puede cambiar la dirección de un pedido ya entregado"}

        old_address = order.shipping_address
        order.shipping_address = new_address.strip()
        await db.commit()

        return {
            "success": True,
            "action": "ADDRESS_UPDATED",
            "order_number": order.order_number,
            "old_address": old_address,
            "new_address": order.shipping_address,
        }