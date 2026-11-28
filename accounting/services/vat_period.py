"""
VAT period totals aligned with Tax Management (SaleTax / PurchaseTax categories).

Sales supplies: only STANDARD-rated sales contribute VAT_LIKE output and levies in
the return. Exempt / zero-rated supplies are tracked separately for GRA-style reports.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from django.db.models import DecimalField, Exists, ExpressionWrapper, F, OuterRef, Q, Sum

if TYPE_CHECKING:
    from sales.models import Business


@dataclass
class VATPeriodTotals:
    """All figures are in transaction currency (e.g. GH₵)."""

    output_vat: Decimal
    other_output_taxes: Decimal
    output_nhil: Decimal
    output_getfund: Decimal
    output_levies_other: Decimal
    input_vat_inventory: Decimal
    input_vat_legacy: Decimal
    input_vat_expenses: Decimal
    other_input_taxes: Decimal

    @property
    def total_input_vat(self) -> Decimal:
        return self.input_vat_inventory + self.input_vat_legacy + self.input_vat_expenses

    @property
    def net_vat(self) -> Decimal:
        return self.output_vat - self.total_input_vat


def _split_non_vat_output(lines) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    nhil = getfund = other = Decimal('0')
    for row in lines:
        amt = row['tax_amount'] or Decimal('0')
        name = (row.get('tax_name') or '').upper()
        if 'NHIL' in name:
            nhil += amt
        elif 'GETFUND' in name or 'COVID' in name:
            getfund += amt
        else:
            other += amt
    total = nhil + getfund + other
    return nhil, getfund, other, total


def _movement_has_supplier_invoice_q(prefix: str = '') -> Q:
    """prefix e.g. '' for StockMovement fields, 'movement__' for PurchaseTax."""
    p = prefix
    return (
        Q(**{f'{p}supplier_invoice_number__isnull': False})
        & ~Q(**{f'{p}supplier_invoice_number': ''})
    )


def compute_vat_period_totals(
    period_start: date,
    period_end: date,
    *,
    business: Optional['Business'] = None,
    include_expense_input_vat: bool = True,
    require_supplier_invoice_for_input: bool = False,
) -> VATPeriodTotals:
    """
    Aggregate output/input VAT for a date range using tax snapshots.

    Output VAT and output levies use only **standard-rated** completed sales (supply
    classification on ``Sale``). Exempt / zero-rated supplies are excluded from these
    buckets (see ``snapshot_sales_for_period`` for their values).

    If ``require_supplier_invoice_for_input`` is True, inventory input VAT counts only
    for purchase movements with a non-empty ``supplier_invoice_number`` (finance
    invoice recorded).
    """
    from accounting.models import Expense, PurchaseTax, Tax
    from inventory.models import StockMovement
    from sales.models import Sale, SaleTax

    cat_vat = Tax.Category.VAT_LIKE
    std = Sale.SupplyVatTreatment.STANDARD

    sale_base = SaleTax.objects.filter(
        sale__sale_date__date__gte=period_start,
        sale__sale_date__date__lte=period_end,
        sale__status='completed',
        sale__supply_vat_treatment=std,
    )
    if business is not None:
        sale_base = sale_base.filter(sale__business=business)

    output_vat = (
        sale_base.filter(tax_category=cat_vat).aggregate(t=Sum('tax_amount'))['t'] or Decimal('0')
    )

    non_vat_qs = sale_base.exclude(tax_category=cat_vat).values('tax_name', 'tax_amount')
    nhil, getfund, levies_other, other_output_total = _split_non_vat_output(list(non_vat_qs))

    pt_base = PurchaseTax.objects.filter(
        movement__movement_type='purchase',
        movement__is_reversed=False,
        movement__created_at__date__gte=period_start,
        movement__created_at__date__lte=period_end,
    )
    if business is not None:
        pt_base = pt_base.filter(business=business)
    if require_supplier_invoice_for_input:
        pt_base = pt_base.filter(_movement_has_supplier_invoice_q('movement__'))

    input_vat_inventory = (
        pt_base.filter(tax_category=cat_vat).aggregate(t=Sum('tax_amount'))['t'] or Decimal('0')
    )

    other_input_taxes = (
        pt_base.exclude(tax_category=cat_vat).aggregate(t=Sum('tax_amount'))['t'] or Decimal('0')
    )

    # Movements without PurchaseTax lines: only safe to include when not scoped to one business.
    legacy_input_vat = Decimal('0')
    if business is None:
        has_pt = PurchaseTax.objects.filter(movement_id=OuterRef('pk'))
        sm = StockMovement.objects.filter(
            movement_type='purchase',
            is_reversed=False,
            created_at__date__gte=period_start,
            created_at__date__lte=period_end,
        )
        if require_supplier_invoice_for_input:
            sm = sm.filter(_movement_has_supplier_invoice_q(''))
        legacy_input_vat = (
            sm.annotate(_has_pt=Exists(has_pt))
            .filter(_has_pt=False)
            .aggregate(t=Sum('input_vat_amount'))['t']
            or Decimal('0')
        )

    input_vat_expenses = Decimal('0')
    if include_expense_input_vat and business is None:
        input_vat_expenses = (
            Expense.objects.filter(
                expense_date__gte=period_start,
                expense_date__lte=period_end,
                status='approved',
            ).aggregate(t=Sum('input_vat_amount'))['t']
            or Decimal('0')
        )

    return VATPeriodTotals(
        output_vat=output_vat,
        other_output_taxes=other_output_total,
        output_nhil=nhil,
        output_getfund=getfund,
        output_levies_other=levies_other,
        input_vat_inventory=input_vat_inventory,
        input_vat_legacy=legacy_input_vat,
        input_vat_expenses=input_vat_expenses,
        other_input_taxes=other_input_taxes,
    )


def snapshot_sales_purchases_for_period(
    period_start: date,
    period_end: date,
    *,
    business: Optional['Business'] = None,
) -> Dict[str, Any]:
    """
    GRA-style snapshot totals (no tax math — for headers and dashboard).
    """
    from inventory.models import StockMovement
    from sales.models import Sale

    std = Sale.SupplyVatTreatment.STANDARD
    ez = [Sale.SupplyVatTreatment.EXEMPT, Sale.SupplyVatTreatment.ZERO_RATED]

    sales_q = Sale.objects.filter(
        status='completed',
        sale_date__date__gte=period_start,
        sale_date__date__lte=period_end,
    )
    if business is not None:
        sales_q = sales_q.filter(business=business)

    total_sales = sales_q.aggregate(t=Sum('total_amount'))['t'] or Decimal('0')

    std_sales = sales_q.filter(supply_vat_treatment=std)
    taxable_expr = ExpressionWrapper(
        F('subtotal') - F('discount_amount'),
        output_field=DecimalField(max_digits=14, decimal_places=2),
    )
    taxable = std_sales.aggregate(t=Sum(taxable_expr))['t'] or Decimal('0')

    exempt_zero = (
        sales_q.filter(supply_vat_treatment__in=ez).aggregate(t=Sum('total_amount'))['t']
        or Decimal('0')
    )

    pm = StockMovement.objects.filter(
        movement_type='purchase',
        is_reversed=False,
        created_at__date__gte=period_start,
        created_at__date__lte=period_end,
    )
    if business is not None:
        from accounting.models import PurchaseTax

        pm = pm.filter(id__in=PurchaseTax.objects.filter(business=business).values('movement_id'))
    purchase_cost = pm.aggregate(t=Sum('total_cost'))['t'] or Decimal('0')

    return {
        'snapshot_total_sales_amount': total_sales,
        'snapshot_taxable_supplies': taxable,
        'snapshot_exempt_zero_rated_sales': exempt_zero,
        'snapshot_total_purchase_cost': purchase_cost,
    }


def sales_by_supply_treatment(
    period_start: date,
    period_end: date,
    *,
    business: Optional['Business'] = None,
) -> List[Dict[str, Any]]:
    from sales.models import Sale

    q = Sale.objects.filter(
        status='completed',
        sale_date__date__gte=period_start,
        sale_date__date__lte=period_end,
    )
    if business is not None:
        q = q.filter(business=business)
    rows = []
    for treat, label in Sale.SupplyVatTreatment.choices:
        sub = q.filter(supply_vat_treatment=treat)
        agg = sub.aggregate(sales_total=Sum('total_amount'))
        rows.append(
            {
                'treatment': treat,
                'label': label,
                'sales_total': agg['sales_total'] or Decimal('0'),
                'count': sub.count(),
            }
        )
    return rows


def output_vat_by_tax_name(
    period_start: date,
    period_end: date,
    *,
    business: Optional['Business'] = None,
) -> List[Dict[str, Any]]:
    """Aggregated SaleTax lines (standard-rated sales only) for dashboard table."""
    from sales.models import Sale, SaleTax

    qs = SaleTax.objects.filter(
        sale__sale_date__date__gte=period_start,
        sale__sale_date__date__lte=period_end,
        sale__status='completed',
        sale__supply_vat_treatment=Sale.SupplyVatTreatment.STANDARD,
    )
    if business is not None:
        qs = qs.filter(sale__business=business)
    return list(
        qs.values('tax_name', 'tax_category')
        .annotate(total=Sum('tax_amount'))
        .order_by('tax_category', 'tax_name')
    )


def build_vat_dashboard_context(
    period_start: date,
    period_end: date,
    *,
    business: Optional['Business'] = None,
    require_supplier_invoice_for_input: bool = False,
) -> Dict[str, Any]:
    """Single bundle for VAT dashboard view (charts + tables + cards)."""
    totals = compute_vat_period_totals(
        period_start,
        period_end,
        business=business,
        include_expense_input_vat=(business is None),
        require_supplier_invoice_for_input=require_supplier_invoice_for_input,
    )
    snap = snapshot_sales_purchases_for_period(period_start, period_end, business=business)
    by_treatment = sales_by_supply_treatment(period_start, period_end, business=business)
    out_by_tax = output_vat_by_tax_name(period_start, period_end, business=business)
    return {
        'totals': totals,
        'snapshot': snap,
        'sales_by_treatment': by_treatment,
        'output_vat_by_tax': out_by_tax,
        'period_start': period_start,
        'period_end': period_end,
        'business': business,
        'require_supplier_invoice_for_input': require_supplier_invoice_for_input,
    }
