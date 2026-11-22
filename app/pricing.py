from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def rental_cost(price_per_hour: Decimal, start: datetime, end: datetime) -> Decimal:
    hours = Decimal((end - start).total_seconds()) / Decimal(3600)
    return (price_per_hour * hours).quantize(CENT, rounding=ROUND_HALF_UP)


def services_cost(items: list[tuple[Decimal, int]]) -> Decimal:
    """items: список (цена за единицу, количество)."""
    return sum((price * qty for price, qty in items), Decimal("0.00")).quantize(CENT)
