"""Reorder report: what to buy from suppliers."""
from decimal import Decimal


def _product_reorder_row(product):
    """Build one reorder row for a product using live stock and product thresholds."""
    retail = product.get_current_stock(unit_type='retail')
    bulk = product.get_current_stock(unit_type='bulk')
    cf = product.conversion_factor or Decimal('1')
    if bulk == 0 and retail > 0 and cf:
        bulk = (retail / cf).quantize(Decimal('0.01'))

    min_retail = product.min_stock_level or product.min_shelf_pieces or Decimal('0')
    min_bulk = product.min_warehouse_boxes or Decimal('0')
    reorder_pt = product.reorder_point or Decimal('0')
    if product.reorder_level:
        reorder_pt = max(reorder_pt, Decimal(str(product.reorder_level)) / cf if cf else Decimal(str(product.reorder_level)))

    target_bulk = product.max_warehouse_boxes or max(reorder_pt, min_bulk, Decimal('1'))
    triggers = []
    if reorder_pt > 0 and bulk <= reorder_pt:
        triggers.append('At/below reorder point')
    if min_bulk > 0 and bulk < min_bulk:
        triggers.append('Below warehouse minimum')
    if min_retail > 0 and retail <= min_retail:
        triggers.append('Low shelf stock')

    needs_reorder = bool(triggers) or retail <= 0

    if needs_reorder:
        shortfall_bulk = max(target_bulk - bulk, Decimal('0'))
        suggested = shortfall_bulk if shortfall_bulk > 0 else max(reorder_pt - bulk, min_bulk - bulk, Decimal('1'))
        suggested = suggested.quantize(Decimal('0.01'))
    else:
        suggested = Decimal('0')

    if retail <= 0:
        status = 'out'
    elif needs_reorder:
        status = 'reorder'
    elif reorder_pt <= 0 and min_bulk <= 0 and min_retail <= 0:
        status = 'unset'
    else:
        status = 'ok'

    return {
        'product': product,
        'retail_on_hand': retail,
        'bulk_on_hand': bulk,
        'reorder_point': reorder_pt,
        'min_bulk': min_bulk,
        'min_retail': min_retail,
        'target_bulk': target_bulk,
        'suggested_qty': suggested,
        'needs_reorder': needs_reorder,
        'triggers': triggers,
        'status': status,
        'est_cost': (suggested * (product.cost_price or Decimal('0'))).quantize(Decimal('0.01')),
    }


def build_reorder_report(products_qs, *, show_all=False, search='', supplier_id=None):
    """Return sorted list of reorder rows and summary counts."""
    if search:
        from django.db.models import Q
        products_qs = products_qs.filter(
            Q(name__icontains=search) | Q(sku__icontains=search) | Q(barcode__icontains=search)
        )
    if supplier_id:
        products_qs = products_qs.filter(supplier_id=supplier_id)

    rows = []
    counts = {'reorder': 0, 'out': 0, 'ok': 0, 'unset': 0}
    for product in products_qs:
        row = _product_reorder_row(product)
        counts[row['status']] = counts.get(row['status'], 0) + 1
        if show_all or row['needs_reorder'] or row['status'] in ('out', 'unset'):
            rows.append(row)

    def sort_key(r):
        order = {'out': 0, 'reorder': 1, 'unset': 2, 'ok': 3}
        return (order.get(r['status'], 9), r['bulk_on_hand'], r['product'].name)

    rows.sort(key=sort_key)
    return rows, counts
