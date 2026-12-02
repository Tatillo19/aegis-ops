from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Customer, CustomerTier, Order, OrderStatus


async def seed_initial_data(db: AsyncSession) -> None:
    """Inserta clientes y pedidos de prueba solo si la base de datos está vacía."""
    result = await db.execute(select(Customer).limit(1))
    if result.scalar_one_or_none() is not None:
        return

    c1 = Customer(
        full_name="Elena Navarro",
        email="elena.navarro@techcorp.es",
        tier=CustomerTier.VIP,
        risk_score=Decimal("0.05"),
    )
    c2 = Customer(
        full_name="Carlos Mendoza",
        email="carlos.mendoza@gmail.com",
        tier=CustomerTier.STANDARD,
        risk_score=Decimal("0.78"),
    )
    db.add_all([c1, c2])
    await db.flush()

    orders = [
        Order(
            order_number="ORD-2026-1001",
            customer_id=c1.id,
            status=OrderStatus.DELIVERED,
            total_amount=Decimal("24.90"),
            items_summary="1x Cable USB-C Thunderbolt 4 Trenzado",
            shipping_address="Calle Serrano 45, 28001 Madrid",
        ),
        Order(
            order_number="ORD-2026-1002",
            customer_id=c1.id,
            status=OrderStatus.SHIPPED,
            total_amount=Decimal("1299.00"),
            items_summary="1x Estación de Trabajo Mini PC Ryzen AI",
            shipping_address="Calle Serrano 45, 28001 Madrid",
        ),
        Order(
            order_number="ORD-2026-2005",
            customer_id=c2.id,
            status=OrderStatus.DELIVERED,
            total_amount=Decimal("489.50"),
            items_summary="1x Monitor OLED 27 pulgadas 240Hz",
            shipping_address="Av. Diagonal 310, 08013 Barcelona",
        ),
    ]
    db.add_all(orders)
    await db.commit()