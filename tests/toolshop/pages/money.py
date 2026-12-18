from decimal import Decimal


def parse_money(text: str) -> Decimal:
    """'$1,234.50' / '12.01' -> Decimal('1234.50')."""
    return Decimal(text.strip().replace("$", "").replace(",", ""))
