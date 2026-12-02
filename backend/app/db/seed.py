from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.db.models import Customer, CustomerTier, Order, OrderStatus, User, UserRole


async def seed_initial_data(db: AsyncSession) -> None:
    existing_users = await db.scalar(select(User.id).limit(1))
    if not existing_users:
        db.add_all(
            [
                User(
                    email="admin@aegisops.io",
                    full_name="Directora Operaciones",
                    hashed_password=hash_password("Admin1234!"),
                    role=UserRole.ADMIN,
                ),
                User(
                    email="supervisor@aegisops.io",
                    full_name="Supervisor Guardia",
                    hashed_password=hash_password("Super1234!"),
                    role=UserRole.SUPERVISOR,
                ),
                User(
                    email="auditor@aegisops.io",
                    full_name="Auditor Cumplimiento",
                    hashed_password=hash_password("Audit1234!"),
                    role=UserRole.AUDITOR,
                ),
            ]
        )
        await db.commit()

    existing_customer = await db.scalar(select(Customer.id).limit(1))
    if existing_customer:
        return

    elena = Customer(
        full_name="Elena Navarro",
        email="elena.navarro@techcorp.es",
        tier=CustomerTier.VIP,
        risk_score=Decimal("0.05"),
    )
    carlos = Customer(
        full_name="Carlos Mendoza",
        email="carlos.mendoza@gmail.com",
        tier=CustomerTier.STANDARD,
        risk_score=Decimal("0.78"),
    )
    db.add_all([elena, carlos])
    await db.flush()

    db.add_all(
        [
            Order(
                customer_id=elena.id,
                order_number="ORD-2026-1001",
                status=OrderStatus.DELIVERED,
                total_amount_eur=Decimal("24.90"),
                items_summary="Cable USB-C Trenzado 2m",
                shipping_address="Calle de Alcalá 120, 28009 Madrid",
            ),
            Order(
                customer_id=elena.id,
                order_number="ORD-2026-1002",
                status=OrderStatus.SHIPPED,
                total_amount_eur=Decimal("129.00"),
                items_summary="Teclado Mecánico Inalámbrico Pro",
                shipping_address="Calle de Alcalá 120, 28009 Madrid",
            ),
            Order(
                customer_id=carlos.id,
                order_number="ORD-2026-2005",
                status=OrderStatus.DELIVERED,
                total_amount_eur=Decimal("489.50"),
                items_summary="Monitor OLED 27 pulgadas 240Hz",
                shipping_address="Avenida Diagonal 450, 08006 Barcelona",
            ),
        ]
    )
    await db.commit()