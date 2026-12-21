"""Monetary inputs and outputs are integer cents. Never average displayed prices."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def _decimal(value: int | str | Decimal) -> Decimal:
    if type(value) not in (int, str, Decimal):
        raise TypeError("Use integer cents or an exact decimal string.")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("A valid decimal is required.") from exc
    if not number.is_finite():
        raise ValueError("A finite decimal is required.")
    return number


def _round_ratio(amount: int, units: int) -> int:
    # Integer math keeps the half-cent boundary exact for arbitrarily large amounts.
    whole, remainder = divmod(abs(amount), units)
    rounded = whole + (2 * remainder >= units)
    return -rounded if amount < 0 else rounded


def compute_cost(total_cents: int, quantity_kg: int) -> int:
    """Unit cost. Round once, at the display boundary."""
    if type(total_cents) is not int or type(quantity_kg) is not int:
        raise TypeError("Use whole cents and kilograms.")
    if quantity_kg <= 0 or total_cents < 0:
        raise ValueError("Expected positive kilograms and nonnegative total cost.")
    return _round_ratio(total_cents, quantity_kg)


def compute_variance(actual: int | Decimal, reference: int | Decimal) -> Decimal:
    """Signed percentage change relative to the original value."""
    baseline = _decimal(reference)
    if baseline <= 0:
        raise ValueError("A positive reference is required.")
    return (_decimal(actual) - baseline) * 100 / baseline


def convert_currency(amount_cents: int, rate: Decimal | str) -> int:
    """Apply a quote-per-base rate to an entire line, then round to the nearest cent."""
    if type(amount_cents) is not int:
        raise TypeError("Use whole cents.")
    factor = _decimal(rate)
    if factor <= 0:
        raise ValueError("FX rate must be positive.")
    numerator, denominator = factor.as_integer_ratio()
    return _round_ratio(amount_cents * numerator, denominator)


def percentage(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return str(rounded) if rounded else "0.0"


def cost_figures(total_cents: int, quantity_kg: int, contract_cents: int) -> dict:
    """Compare totals so the variance and overcharge retain sub-cent unit differences."""
    expected = contract_cents * quantity_kg
    return {
        "total_cents": total_cents,
        "quantity_kg": quantity_kg,
        "contract_cents": contract_cents,
        "cost_per_kg_cents": compute_cost(total_cents, quantity_kg),
        "variance_pct": percentage(compute_variance(total_cents, expected)),
        "overcharge_cents": max(0, total_cents - expected),
    }
