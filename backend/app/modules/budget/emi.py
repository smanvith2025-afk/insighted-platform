"""Pure Decimal deterministic EMI calculator (Phase 4C-D, Feature #16).

Strict Financial-Integrity Invariants:
- Zero floating-point arithmetic; every calculation uses Python `Decimal` (`prec = 28`)
  with paise rounding via `ROUND_HALF_UP`.
- Supports `zero_interest` and `standard_reducing_balance` modes.
- Includes down payment, processing fee, and GST on processing fee.
- Final installment reconciles principal to guarantee `sum(principal_m) == financed_principal_inr`
  and `schedule[-1].closing_balance_inr == Decimal("0.00")` identically.
- Exposes `effective_cost_vs_cash_inr` so upfront fees + GST are visible even at 0% interest.
- Emits mandatory non-lender educational disclaimer on every result.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow, localcontext
from typing import Literal

EmiMode = Literal["zero_interest", "standard_reducing_balance"]

MIN_ITEM_PRICE_INR = Decimal("100.00")
MAX_ITEM_PRICE_INR = Decimal("1000000.00")
MAX_ANNUAL_RATE_PCT = Decimal("48.00")
MIN_TENURE_MONTHS = 1
MAX_TENURE_MONTHS = 60
MAX_PROCESSING_FEE_INR = Decimal("50000.00")
MAX_FEE_GST_PCT = Decimal("28.00")
DEFAULT_FEE_GST_PCT = Decimal("18.00")

EMI_DISCLAIMER = (
    "Educational estimate only — not a lender or bank offer. Verify exact APR, foreclosure "
    "charges, merchant discounts, and GST on interest/fees directly with your issuer before applying."
)

_QUANT_2DP = Decimal("0.01")
_ZERO = Decimal("0.00")
_ONE = Decimal("1")
_TWELVE = Decimal("12")
_HUNDRED = Decimal("100")
_TWELVE_HUNDRED = Decimal("1200")


class EmiValidationError(ValueError):
    """Raised when an EMI calculation parameter is non-Decimal, non-finite, or out of bounds."""


@dataclass(frozen=True)
class EmiScheduleRow:
    month: int
    opening_balance_inr: Decimal
    payment_inr: Decimal
    principal_inr: Decimal
    interest_inr: Decimal
    closing_balance_inr: Decimal


@dataclass(frozen=True)
class EmiCalculationResult:
    emi_mode: EmiMode
    item_price_inr: Decimal
    down_payment_inr: Decimal
    financed_principal_inr: Decimal
    annual_rate_pct: Decimal
    tenure_months: int
    monthly_emi_inr: Decimal
    total_interest_inr: Decimal
    processing_fee_inr: Decimal
    fee_gst_pct: Decimal
    fee_gst_inr: Decimal
    total_fees_with_gst_inr: Decimal
    total_payable_inr: Decimal
    effective_cost_vs_cash_inr: Decimal
    effective_annualized_cost_pct: Decimal
    schedule_preview: tuple[EmiScheduleRow, ...]
    disclaimer: str = EMI_DISCLAIMER


def _round2(value: Decimal) -> Decimal:
    try:
        quantized = value.quantize(_QUANT_2DP, rounding=ROUND_HALF_UP)
    except (InvalidOperation, Overflow) as exc:
        raise EmiValidationError(f"Decimal rounding overflow or invalid operation: {exc}") from exc
    if quantized == _ZERO:
        return _ZERO
    return quantized


def _require_decimal(value: Decimal, field_name: str) -> Decimal:
    if not isinstance(value, Decimal):
        raise EmiValidationError(f"{field_name} must be Decimal, got {type(value).__name__}.")
    if not value.is_finite():
        raise EmiValidationError(f"{field_name} must be a finite Decimal.")
    return value


def calculate_emi(
    *,
    item_price_inr: Decimal,
    down_payment_inr: Decimal = _ZERO,
    annual_rate_pct: Decimal = _ZERO,
    tenure_months: int,
    processing_fee_inr: Decimal = _ZERO,
    fee_gst_pct: Decimal = DEFAULT_FEE_GST_PCT,
) -> EmiCalculationResult:
    """Compute a deterministic Decimal EMI estimate and reconciled amortization schedule."""
    if isinstance(tenure_months, bool) or not isinstance(tenure_months, int):
        raise EmiValidationError("tenure_months must be an integer.")
    if tenure_months < MIN_TENURE_MONTHS or tenure_months > MAX_TENURE_MONTHS:
        raise EmiValidationError(
            f"tenure_months must be between {MIN_TENURE_MONTHS} and {MAX_TENURE_MONTHS}."
        )

    raw_price = _require_decimal(item_price_inr, "item_price_inr")
    raw_down = _require_decimal(down_payment_inr, "down_payment_inr")
    raw_rate = _require_decimal(annual_rate_pct, "annual_rate_pct")
    raw_fee = _require_decimal(processing_fee_inr, "processing_fee_inr")
    raw_gst = _require_decimal(fee_gst_pct, "fee_gst_pct")

    if raw_price < Decimal("0") or raw_down < Decimal("0") or raw_fee < Decimal("0"):
        raise EmiValidationError("Monetary inputs cannot be negative.")
    if raw_price < MIN_ITEM_PRICE_INR or raw_price > MAX_ITEM_PRICE_INR:
        raise EmiValidationError(
            f"item_price_inr must be between {MIN_ITEM_PRICE_INR} and {MAX_ITEM_PRICE_INR}."
        )
    if raw_down >= raw_price:
        raise EmiValidationError("down_payment_inr must be strictly less than item_price_inr.")
    if raw_rate < Decimal("0") or raw_rate > MAX_ANNUAL_RATE_PCT:
        raise EmiValidationError(f"annual_rate_pct must be between 0.00 and {MAX_ANNUAL_RATE_PCT}.")
    if raw_fee > MAX_PROCESSING_FEE_INR:
        raise EmiValidationError(f"processing_fee_inr cannot exceed {MAX_PROCESSING_FEE_INR}.")
    if raw_gst < Decimal("0") or raw_gst > MAX_FEE_GST_PCT:
        raise EmiValidationError(f"fee_gst_pct must be between 0.00 and {MAX_FEE_GST_PCT}.")

    price_q = _round2(raw_price)
    down_q = _round2(raw_down)
    rate_q = _round2(raw_rate)
    fee_q = _round2(raw_fee)
    gst_pct_q = _round2(raw_gst)

    if down_q >= price_q:
        raise EmiValidationError("down_payment_inr must be strictly less than item_price_inr.")
    if raw_rate > Decimal("0") and rate_q == _ZERO:
        raise EmiValidationError(
            "annual_rate_pct is below minimum supported precision (0.01%) and would round to 0.00%."
        )

    with localcontext() as ctx:
        ctx.prec = 28
        try:
            financed = _round2(price_q - down_q)
            if financed <= _ZERO:
                raise EmiValidationError("financed_principal_inr must be strictly positive.")

            fee_gst = _round2((fee_q * gst_pct_q) / _HUNDRED)
            total_fees = _round2(fee_q + fee_gst)

            if rate_q == _ZERO:
                emi_mode: EmiMode = "zero_interest"
                monthly_rate = Decimal("0")
                monthly_emi = _round2(financed / Decimal(tenure_months))
            else:
                emi_mode = "standard_reducing_balance"
                monthly_rate = rate_q / _TWELVE_HUNDRED
                factor = (_ONE + monthly_rate) ** tenure_months
                denom = factor - _ONE
                if denom <= Decimal("0"):
                    raise EmiValidationError("Invalid interest rate factor encountered.")
                monthly_emi = _round2((financed * monthly_rate * factor) / denom)

            schedule: list[EmiScheduleRow] = []
            opening = financed
            total_interest = _ZERO
            total_installments = _ZERO

            for month in range(1, tenure_months + 1):
                interest_m = _ZERO if emi_mode == "zero_interest" else _round2(opening * monthly_rate)
                if month < tenure_months:
                    principal_m = _round2(monthly_emi - interest_m)
                    if principal_m < _ZERO:
                        principal_m = _ZERO
                    if principal_m > opening:
                        principal_m = opening
                    payment_m = _round2(principal_m + interest_m)
                else:
                    # Final installment reconciles exact residual principal to guarantee 0.00 balance.
                    principal_m = opening
                    payment_m = _round2(principal_m + interest_m)

                closing = _round2(opening - principal_m)
                schedule.append(
                    EmiScheduleRow(
                        month=month,
                        opening_balance_inr=opening,
                        payment_inr=payment_m,
                        principal_inr=principal_m,
                        interest_inr=interest_m,
                        closing_balance_inr=closing,
                    )
                )
                total_interest = _round2(total_interest + interest_m)
                total_installments = _round2(total_installments + payment_m)
                opening = closing

            total_payable = _round2(down_q + total_installments + total_fees)
            effective_cost = _round2(total_payable - price_q)
            effective_annual_pct = _round2(
                (effective_cost / financed) * (_TWELVE / Decimal(tenure_months)) * _HUNDRED
            )
        except (InvalidOperation, Overflow) as exc:
            raise EmiValidationError(f"EMI arithmetic error: {exc}") from exc

    return EmiCalculationResult(
        emi_mode=emi_mode,
        item_price_inr=price_q,
        down_payment_inr=down_q,
        financed_principal_inr=financed,
        annual_rate_pct=rate_q,
        tenure_months=tenure_months,
        monthly_emi_inr=monthly_emi,
        total_interest_inr=total_interest,
        processing_fee_inr=fee_q,
        fee_gst_pct=gst_pct_q,
        fee_gst_inr=fee_gst,
        total_fees_with_gst_inr=total_fees,
        total_payable_inr=total_payable,
        effective_cost_vs_cash_inr=effective_cost,
        effective_annualized_cost_pct=effective_annual_pct,
        schedule_preview=tuple(schedule),
    )
