"""
POS checkout tax engine — accountant-controlled only.

Per-business Tax rows (accounting.models.Tax) define rates and categories. POS reads
those records and applies rates at sale time only; it never edits tax definitions.

Snapshots are stored on Sale via SaleTax so historical invoices do not change when
accountant updates master data later.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, List, Optional, TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

if TYPE_CHECKING:
    from sales.models import Business

Q2 = Decimal('0.01')

VAT_LIKE = 'VAT_LIKE'


@dataclass
class CheckoutTaxLine:
    """One applied tax line (amount snapshot for SaleTax rows)."""
    tax_id: int
    name: str
    rate: Decimal
    amount: Decimal
    category: str = VAT_LIKE


@dataclass
class CheckoutTaxResult:
    """Cart / invoice totals after applying enabled taxes for the business."""
    subtotal: Decimal
    discount_amount: Decimal
    taxable_base: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    price_tax_inclusive: bool
    lines: List[CheckoutTaxLine] = field(default_factory=list)
    # Legacy receipt columns (best-effort match on tax name)
    nhil_amount: Decimal = Decimal('0')
    getfund_amount: Decimal = Decimal('0')
    vat_amount: Decimal = Decimal('0')
    covid_levy_amount: Decimal = Decimal('0')


@dataclass
class TaxComponentResult:
    """Display breakdown for POS cart summary."""
    code: str
    label: str
    amount: Decimal


def _d(x: Any) -> Decimal:
    if x is None:
        return Decimal('0')
    if isinstance(x, Decimal):
        return x
    return Decimal(str(x))


def get_default_business():
    """First Business row, or None."""
    from sales.models import Business
    return Business.objects.order_by('pk').first()


def get_enabled_taxes_for_business(business: Business, as_of: Optional[Any] = None) -> list:
    """
    Active taxes for this business whose effective_from / valid_to include ``as_of``
    (defaults to today in the current timezone). POS must not filter or edit this list.
    """
    if not business or not business.vat_registered:
        return []
    from accounting.models import Tax

    d = as_of
    if d is None:
        d = timezone.localdate()
    return list(
        Tax.objects.filter(
            business=business,
            active=True,
        )
        .filter(Q(effective_from__isnull=True) | Q(effective_from__lte=d))
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=d))
        .order_by('name')
    )


def _split_legacy_amounts(lines: List[CheckoutTaxLine]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """
    Map breakdown into legacy nhil/getfund/vat/covid columns.
    VAT column = VAT_LIKE category only; named levies among other categories use heuristics.
    """
    nhil = getfund = vat = covid = Decimal('0')
    for ln in lines:
        if getattr(ln, 'category', VAT_LIKE) == VAT_LIKE:
            vat += ln.amount
            continue
        u = (ln.name or '').upper()
        if 'NHIL' in u:
            nhil += ln.amount
        elif 'GETFUND' in u:
            getfund += ln.amount
        elif 'COVID' in u:
            covid += ln.amount
        else:
            nhil += ln.amount
    return nhil, getfund, vat, covid


def compute_checkout_tax(
    *,
    business: Business,
    cart_subtotal: Decimal,
    discount_amount: Decimal = Decimal('0'),
) -> CheckoutTaxResult:
    """
    Calculate tax for a cart or sale using accountant-configured taxes only.

    Exclusive pricing (prices_tax_inclusive=False):
        taxable_base = subtotal - discount
        each tax_amount = taxable_base * tax.rate
        total = taxable_base + sum(tax_amounts)

    Inclusive pricing (prices_tax_inclusive=True):
        shelf total = subtotal - discount (customer pays this)
        combined_rate = sum(enabled rates)
        taxable_base = shelf_total / (1 + combined_rate)
        each tax_amount = taxable_base * tax.rate (rounded; last line adjusted for penny drift)
    """
    subtotal = _d(cart_subtotal).quantize(Q2, rounding=ROUND_HALF_UP)
    discount = _d(discount_amount).quantize(Q2, rounding=ROUND_HALF_UP)
    shelf_total = (subtotal - discount).quantize(Q2, rounding=ROUND_HALF_UP)
    if shelf_total < 0:
        shelf_total = Decimal('0')

    if not business or not business.vat_registered:
        return CheckoutTaxResult(
            subtotal=subtotal,
            discount_amount=discount,
            taxable_base=shelf_total,
            tax_amount=Decimal('0'),
            total_amount=shelf_total,
            price_tax_inclusive=False,
            lines=[],
        )

    taxes = get_enabled_taxes_for_business(business)
    inclusive = bool(getattr(business, 'prices_tax_inclusive', False))

    if not taxes:
        return CheckoutTaxResult(
            subtotal=subtotal,
            discount_amount=discount,
            taxable_base=shelf_total,
            tax_amount=Decimal('0'),
            total_amount=shelf_total,
            price_tax_inclusive=inclusive,
            lines=[],
        )

    combined = sum((_d(t.rate) for t in taxes), Decimal('0'))
    lines: List[CheckoutTaxLine] = []

    if inclusive:
        if combined <= 0:
            taxable_base = shelf_total
        else:
            taxable_base = (shelf_total / (Decimal('1') + combined)).quantize(
                Q2, rounding=ROUND_HALF_UP
            )
        tax_sum = Decimal('0')
        for t in taxes:
            r = _d(t.rate)
            amt = (taxable_base * r).quantize(Q2, rounding=ROUND_HALF_UP)
            cat = getattr(t, 'category', VAT_LIKE) or VAT_LIKE
            lines.append(
                CheckoutTaxLine(tax_id=t.id, name=t.name, rate=r, amount=amt, category=cat)
            )
            tax_sum += amt
        diff = shelf_total - taxable_base - tax_sum
        if diff != 0 and lines:
            last = lines[-1]
            new_amt = (last.amount + diff).quantize(Q2, rounding=ROUND_HALF_UP)
            lines[-1] = CheckoutTaxLine(
                last.tax_id, last.name, last.rate, new_amt, category=last.category
            )
            tax_sum += diff
        nhil, getfund, vat, covid = _split_legacy_amounts(lines)
        return CheckoutTaxResult(
            subtotal=subtotal,
            discount_amount=discount,
            taxable_base=taxable_base,
            tax_amount=tax_sum.quantize(Q2),
            total_amount=shelf_total,
            price_tax_inclusive=True,
            lines=lines,
            nhil_amount=nhil,
            getfund_amount=getfund,
            vat_amount=vat,
            covid_levy_amount=covid,
        )

    # Tax-exclusive: add tax on top of net after discount
    taxable_base = shelf_total
    tax_sum = Decimal('0')
    for t in taxes:
        r = _d(t.rate)
        amt = (taxable_base * r).quantize(Q2, rounding=ROUND_HALF_UP)
        cat = getattr(t, 'category', VAT_LIKE) or VAT_LIKE
        lines.append(
            CheckoutTaxLine(tax_id=t.id, name=t.name, rate=r, amount=amt, category=cat)
        )
        tax_sum += amt
    nhil, getfund, vat, covid = _split_legacy_amounts(lines)
    return CheckoutTaxResult(
        subtotal=subtotal,
        discount_amount=discount,
        taxable_base=taxable_base,
        tax_amount=tax_sum.quantize(Q2),
        total_amount=(taxable_base + tax_sum).quantize(Q2),
        price_tax_inclusive=False,
        lines=lines,
        nhil_amount=nhil,
        getfund_amount=getfund,
        vat_amount=vat,
        covid_levy_amount=covid,
    )


def compute_input_tax_on_exclusive_net(*, business: 'Business', net_total: Decimal) -> CheckoutTaxResult:
    """
    Input tax when stock was received at **net (tax-exclusive)** cost.

    Applies each enabled Tax to the **same** net base (parallel stack), matching the
    exclusive branch of ``compute_checkout_tax``. Does **not** use
    ``Business.prices_tax_inclusive`` — POS display mode must not change purchase VAT.

    Use when the warehouse recorded cost as not VAT inclusive; the accountant then
    confirms supplier tax on top of that net and snapshots ``PurchaseTax`` lines.
    """
    subtotal = _d(net_total).quantize(Q2, rounding=ROUND_HALF_UP)
    discount = Decimal('0')
    shelf_total = subtotal
    if shelf_total < 0:
        shelf_total = Decimal('0')

    if not business or not business.vat_registered:
        return CheckoutTaxResult(
            subtotal=subtotal,
            discount_amount=discount,
            taxable_base=shelf_total,
            tax_amount=Decimal('0'),
            total_amount=shelf_total,
            price_tax_inclusive=False,
            lines=[],
        )

    taxes = get_enabled_taxes_for_business(business)
    if not taxes:
        return CheckoutTaxResult(
            subtotal=subtotal,
            discount_amount=discount,
            taxable_base=shelf_total,
            tax_amount=Decimal('0'),
            total_amount=shelf_total,
            price_tax_inclusive=False,
            lines=[],
        )

    taxable_base = shelf_total
    tax_sum = Decimal('0')
    lines: List[CheckoutTaxLine] = []
    for t in taxes:
        r = _d(t.rate)
        amt = (taxable_base * r).quantize(Q2, rounding=ROUND_HALF_UP)
        cat = getattr(t, 'category', VAT_LIKE) or VAT_LIKE
        lines.append(
            CheckoutTaxLine(tax_id=t.id, name=t.name, rate=r, amount=amt, category=cat)
        )
        tax_sum += amt
    nhil, getfund, vat, covid = _split_legacy_amounts(lines)
    return CheckoutTaxResult(
        subtotal=subtotal,
        discount_amount=discount,
        taxable_base=taxable_base,
        tax_amount=tax_sum.quantize(Q2),
        total_amount=(taxable_base + tax_sum).quantize(Q2),
        price_tax_inclusive=False,
        lines=lines,
        nhil_amount=nhil,
        getfund_amount=getfund,
        vat_amount=vat,
        covid_levy_amount=covid,
    )


def breakdown_for_pos_cart(result: CheckoutTaxResult) -> List[TaxComponentResult]:
    """Template-friendly list for POS sidebar."""
    return [
        TaxComponentResult(code=str(ln.tax_id), label=ln.name, amount=ln.amount)
        for ln in result.lines
    ]


# --- Backwards-compatible helpers used by utils / returns ---


