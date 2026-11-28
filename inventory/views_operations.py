"""Stock adjustments, stock take, vendor returns, reorder — market-standard ops."""
from decimal import Decimal
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from core.models import AuditLog
from inventory.models import (
    Category,
    Product,
    StockAdjustment,
    StockTake,
    StockTakeLine,
    Supplier,
    VendorReturn,
    VendorReturnLine,
)
from inventory.services.reorder_service import build_reorder_report
from inventory.utils_movements import create_adjustment_movement


def _is_manager(profile):
    return profile.is_manager


def _ops_url(profile, mm_name, stock_name):
    return mm_name if _is_manager(profile) else stock_name


def _inventory_access(profile):
    return profile.is_manager or profile.is_stock_keeper or profile.can_manage_inventory


@login_required
def stock_adjustment_list(request):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    adjustments = StockAdjustment.objects.select_related('product', 'adjusted_by').order_by('-created_at')
    paginator = Paginator(adjustments, 25)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'inventory/operations/stock_adjustment_list.html', {
        'page_obj': page_obj,
        'profile': profile,
    })


@login_required
@transaction.atomic
def stock_adjustment_create(request):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    products = Product.objects.filter(is_active=True).order_by('name')
    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        adjustment_type = request.POST.get('adjustment_type', 'correction')
        quantity = Decimal(str(request.POST.get('quantity') or '0'))
        reason = (request.POST.get('reason') or '').strip()
        if not product_id or quantity <= 0:
            messages.error(request, 'Select a product and enter a quantity.')
            return redirect(request.path)
        product = get_object_or_404(Product, id=product_id, is_active=True)
        previous_stock = product.get_current_stock(unit_type='retail')
        if adjustment_type == 'add':
            adjustment_qty = quantity
        elif adjustment_type == 'remove':
            adjustment_qty = -quantity
        else:
            adjustment_qty = quantity - previous_stock

        create_adjustment_movement(
            product=product,
            quantity=adjustment_qty,
            unit_type='piece',
            adjustment_type=adjustment_type,
            reference_type='StockAdjustment',
            reference_id='',
            created_by=request.user,
            notes=reason,
        )
        new_stock = product.get_current_stock(unit_type='retail')
        StockAdjustment.objects.create(
            product=product,
            adjustment_type=adjustment_type,
            quantity=abs(adjustment_qty),
            previous_stock=previous_stock,
            new_stock=new_stock,
            reason=reason,
            adjusted_by=request.user,
            is_approved=True,
            approved_by=request.user if profile.is_manager else None,
        )
        messages.success(request, f'Stock adjusted for {product.name}.')
        return redirect('mm_stock_adjustment_list' if profile.is_manager else 'stock_adjustment_list')

    return render(request, 'inventory/operations/stock_adjustment_form.html', {
        'products': products,
        'adjustment_types': StockAdjustment.ADJUSTMENT_TYPES,
        'profile': profile,
    })


@login_required
def stock_take_list(request):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    takes = StockTake.objects.select_related('counted_by').order_by('-created_at')
    paginator = Paginator(takes, 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    draft_count = StockTake.objects.filter(status='draft').count()
    return render(request, 'inventory/operations/stock_take_list.html', {
        'page_obj': page_obj,
        'profile': profile,
        'draft_count': draft_count,
    })


@login_required
def stock_take_create(request):
    """Show setup form (GET) or create a scoped stock take (POST)."""
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    categories = Category.objects.filter(is_active=True).order_by('name')
    if request.method == 'GET':
        if StockTake.objects.filter(status='draft').exists():
            messages.info(request, 'You already have an open stock take. Complete or cancel it before starting another.')
        return render(request, 'inventory/operations/stock_take_start.html', {
            'categories': categories,
            'profile': profile,
        })

    if StockTake.objects.filter(status='draft').exists():
        messages.error(request, 'Finish or cancel the current open stock take first.')
        return redirect(_ops_url(profile, 'mm_stock_take_list', 'stock_take_list'))

    scope = request.POST.get('scope', 'in_stock')
    category_id = request.POST.get('category_id') or None
    notes = (request.POST.get('notes') or '').strip()

    products = Product.objects.filter(is_active=True).select_related('category')
    if scope == 'category' and category_id:
        products = products.filter(Q(category_id=category_id) | Q(category__parent_id=category_id))
    elif scope == 'in_stock':
        products = [p for p in products if p.get_current_stock(unit_type='retail') > 0]

    if not products:
        messages.error(request, 'No products matched your selection. Try "All active products" or another category.')
        return redirect(_ops_url(profile, 'mm_stock_take_create', 'stock_take_create'))

    ref = f"ST-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
    stock_take = StockTake.objects.create(reference=ref, counted_by=request.user, notes=notes)
    line_count = 0
    for product in products:
        sys_qty = product.get_current_stock(unit_type='retail')
        StockTakeLine.objects.create(
            stock_take=stock_take,
            product=product,
            system_qty=sys_qty,
            counted_qty=sys_qty,
        )
        line_count += 1
    messages.success(request, f'Stock take {ref} started with {line_count} product(s). Count what is on the shelf and enter quantities.')
    detail_url = _ops_url(profile, 'mm_stock_take_detail', 'stock_take_detail')
    return redirect(detail_url, take_id=stock_take.id)


@login_required
def stock_take_detail(request, take_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    stock_take = get_object_or_404(StockTake, id=take_id)
    lines = stock_take.lines.select_related('product').order_by('product__name')
    search = (request.GET.get('search') or request.POST.get('search') or '').strip().lower()
    if search:
        lines = [ln for ln in lines if search in ln.product.name.lower() or search in (ln.product.sku or '').lower()]

    variance_lines = [ln for ln in stock_take.lines.all() if ln.variance != 0]
    total_variance = sum(abs(ln.variance) for ln in variance_lines)

    if request.method == 'POST' and stock_take.status == 'draft':
        all_lines = stock_take.lines.select_related('product').order_by('product__name')
        for line in all_lines:
            key = f'counted_{line.id}'
            if key in request.POST:
                try:
                    line.counted_qty = Decimal(str(request.POST.get(key) or '0'))
                    line.save()
                except Exception:
                    pass
        if request.POST.get('action') == 'complete':
            complete_url = _ops_url(profile, 'mm_stock_take_complete', 'stock_take_complete')
            return redirect(complete_url, take_id=stock_take.id)
        messages.success(request, 'Counts saved.')
        detail_url = _ops_url(profile, 'mm_stock_take_detail', 'stock_take_detail')
        return redirect(f'{request.path}?search={search}' if search else request.path)

    return render(request, 'inventory/operations/stock_take_detail.html', {
        'stock_take': stock_take,
        'lines': lines,
        'profile': profile,
        'search': search,
        'variance_count': len(variance_lines),
        'total_variance': total_variance,
    })


@login_required
@transaction.atomic
def stock_take_complete(request, take_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    stock_take = get_object_or_404(StockTake, id=take_id, status='draft')
    for line in stock_take.lines.select_related('product'):
        if line.applied or line.variance == 0:
            continue
        product = line.product
        prev = line.system_qty
        create_adjustment_movement(
            product=product,
            quantity=line.variance,
            unit_type='piece',
            adjustment_type='correction',
            reference_type='StockTake',
            reference_id=stock_take.reference,
            created_by=request.user,
            notes=f'Stock take {stock_take.reference}',
        )
        StockAdjustment.objects.create(
            product=product,
            adjustment_type='correction',
            quantity=abs(line.variance),
            previous_stock=prev,
            new_stock=line.counted_qty,
            reason=f'Stock take {stock_take.reference}',
            adjusted_by=request.user,
            is_approved=True,
        )
        line.applied = True
        line.save(update_fields=['applied'])

    stock_take.status = 'completed'
    stock_take.completed_at = timezone.now()
    stock_take.save(update_fields=['status', 'completed_at'])
    messages.success(request, f'Stock take {stock_take.reference} completed. Variances posted.')
    return redirect(_ops_url(profile, 'mm_stock_take_list', 'stock_take_list'))


@login_required
@transaction.atomic
def stock_take_cancel(request, take_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    stock_take = get_object_or_404(StockTake, id=take_id, status='draft')
    stock_take.status = 'cancelled'
    stock_take.save(update_fields=['status'])
    messages.info(request, f'Stock take {stock_take.reference} cancelled. No stock changes were made.')
    return redirect(_ops_url(profile, 'mm_stock_take_list', 'stock_take_list'))


@login_required
def vendor_return_list(request):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    returns = VendorReturn.objects.select_related('supplier', 'created_by').prefetch_related('lines__product').order_by('-created_at')
    paginator = Paginator(returns, 20)
    page_obj = paginator.get_page(request.GET.get('page'))
    return render(request, 'inventory/operations/vendor_return_list.html', {
        'page_obj': page_obj,
        'profile': profile,
    })


@login_required
@transaction.atomic
def vendor_return_create(request):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    products = Product.objects.filter(is_active=True).select_related('supplier').order_by('name')
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    if request.method == 'POST':
        supplier_id = request.POST.get('supplier_id') or None
        reason = (request.POST.get('reason') or '').strip()
        supplier = Supplier.objects.filter(id=supplier_id).first() if supplier_id else None

        line_products = request.POST.getlist('line_product_id')
        line_qtys = request.POST.getlist('line_quantity')
        line_costs = request.POST.getlist('line_unit_cost')
        parsed_lines = []
        for i, product_id in enumerate(line_products):
            if not product_id:
                continue
            qty = Decimal(str(line_qtys[i] if i < len(line_qtys) else '0'))
            if qty <= 0:
                continue
            product = get_object_or_404(Product, id=product_id, is_active=True)
            unit_cost_raw = line_costs[i] if i < len(line_costs) else ''
            unit_cost = Decimal(str(unit_cost_raw)) if unit_cost_raw else (product.cost_price or Decimal('0'))
            available_bulk = product.get_current_stock(unit_type='bulk')
            if qty > available_bulk:
                messages.error(
                    request,
                    f'{product.name}: cannot return {qty} {product.bulk_unit or "box"} — only {available_bulk} on hand.',
                )
                return redirect(request.path)
            if not supplier and product.supplier_id:
                supplier = product.supplier
            parsed_lines.append({'product': product, 'quantity': qty, 'unit_cost': unit_cost})

        if not parsed_lines:
            messages.error(request, 'Add at least one product with a quantity.')
            return redirect(request.path)

        ref = f"RTV-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
        vret = VendorReturn.objects.create(
            reference_id=ref,
            supplier=supplier,
            reason=reason,
            created_by=request.user,
            status='posted',
            posted_at=timezone.now(),
        )
        for row in parsed_lines:
            product = row['product']
            qty = row['quantity']
            prev_bulk = product.get_current_stock(unit_type='bulk')
            VendorReturnLine.objects.create(
                vendor_return=vret,
                product=product,
                quantity=qty,
                unit_cost=row['unit_cost'],
                notes=reason,
            )
            create_adjustment_movement(
                product=product,
                quantity=-qty,
                unit_type='box',
                adjustment_type='correction',
                reference_type='RTV',
                reference_id=ref,
                created_by=request.user,
                notes=reason or f'Return to vendor {ref}',
            )
            product.refresh_from_db()
            new_bulk = product.get_current_stock(unit_type='bulk')
            StockAdjustment.objects.create(
                product=product,
                adjustment_type='remove',
                quantity=qty,
                previous_stock=prev_bulk,
                new_stock=new_bulk,
                reason=f'Vendor return {ref}: {reason}',
                adjusted_by=request.user,
                is_approved=True,
            )
            if getattr(product, 'allow_serial', False):
                from inventory.models import ProductSerial
                ProductSerial.objects.filter(product=product, status='in_stock').update(status='rtv')

        AuditLog.objects.create(
            user=request.user,
            action_type='create',
            description=f'Vendor return {ref}: {len(parsed_lines)} line(s) to {supplier.name if supplier else "supplier"}',
            related_object_type='VendorReturn',
        )
        messages.success(request, f'Return {ref} posted. Stock reduced for {len(parsed_lines)} product(s).')
        detail_url = _ops_url(profile, 'mm_vendor_return_detail', 'vendor_return_detail')
        return redirect(detail_url, return_id=vret.id)

    import json
    products_json = [{
        'id': p.id,
        'name': p.name,
        'sku': p.sku or '',
        'bulk_unit': p.bulk_unit or 'box',
        'bulk_stock': str(p.get_current_stock(unit_type='bulk')),
        'cost_price': str(p.cost_price or 0),
        'supplier_id': p.supplier_id,
        'supplier_name': p.supplier.name if p.supplier else '',
    } for p in products]
    return render(request, 'inventory/operations/vendor_return_form.html', {
        'products': products,
        'products_json': json.dumps(products_json),
        'suppliers': suppliers,
        'profile': profile,
    })


@login_required
def vendor_return_detail(request, return_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    vret = get_object_or_404(
        VendorReturn.objects.select_related('supplier', 'created_by').prefetch_related('lines__product'),
        id=return_id,
    )
    line_rows = []
    total_value = Decimal('0')
    for ln in vret.lines.all():
        line_total = (ln.quantity * ln.unit_cost).quantize(Decimal('0.01'))
        total_value += line_total
        line_rows.append({'line': ln, 'line_total': line_total})
    return render(request, 'inventory/operations/vendor_return_detail.html', {
        'vendor_return': vret,
        'line_rows': line_rows,
        'total_value': total_value,
        'profile': profile,
    })


@login_required
def vendor_return_print(request, return_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        return redirect('dashboard')

    vret = get_object_or_404(
        VendorReturn.objects.select_related('supplier', 'created_by').prefetch_related('lines__product'),
        id=return_id,
    )
    line_rows = []
    total_value = Decimal('0')
    for ln in vret.lines.all():
        line_total = (ln.quantity * ln.unit_cost).quantize(Decimal('0.01'))
        total_value += line_total
        line_rows.append({'line': ln, 'line_total': line_total})
    return render(request, 'inventory/operations/vendor_return_print.html', {
        'vendor_return': vret,
        'line_rows': line_rows,
        'total_value': total_value,
        'printed_at': timezone.now(),
        'profile': profile,
    })


@login_required
def reorder_report(request):
    profile = request.user.userprofile
    from core.mini_shop import mini_shop_mode_enabled
    if mini_shop_mode_enabled() and profile.is_manager:
        from django.urls import reverse
        qs = request.META.get('QUERY_STRING', '')
        url = reverse('mm_restock')
        if qs:
            url = f'{url}?{qs}'
        else:
            url = f'{url}?tab=reorder'
        return redirect(url)
    if not _inventory_access(profile):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')

    show_all = request.GET.get('view') == 'all'
    search = (request.GET.get('search') or '').strip()
    supplier_id = request.GET.get('supplier') or None
    products_qs = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    items, counts = build_reorder_report(
        products_qs,
        show_all=show_all,
        search=search,
        supplier_id=supplier_id,
    )
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    total_est = sum((row['est_cost'] for row in items if row['needs_reorder']), Decimal('0'))
    po_url = 'manager_create_purchase_order' if profile.is_manager else 'create_purchase_order'
    return render(request, 'inventory/operations/reorder_report.html', {
        'items': items,
        'counts': counts,
        'profile': profile,
        'show_all': show_all,
        'search': search,
        'selected_supplier': supplier_id,
        'suppliers': suppliers,
        'total_est': total_est,
        'po_url_name': po_url,
    })


@login_required
def api_product_stock(request):
    """JSON: on-hand stock for vendor return / ops forms."""
    product_id = request.GET.get('product_id')
    if not product_id:
        return JsonResponse({'error': 'product_id required'}, status=400)
    product = Product.objects.filter(id=product_id, is_active=True).select_related('supplier').first()
    if not product:
        return JsonResponse({'error': 'Not found'}, status=404)
    return JsonResponse({
        'id': product.id,
        'name': product.name,
        'bulk_stock': str(product.get_current_stock(unit_type='bulk')),
        'retail_stock': str(product.get_current_stock(unit_type='retail')),
        'bulk_unit': product.bulk_unit or 'box',
        'retail_unit': product.retail_unit or 'piece',
        'cost_price': str(product.cost_price or 0),
        'supplier_id': product.supplier_id,
        'supplier_name': product.supplier.name if product.supplier else '',
    })


@login_required
def api_product_by_barcode(request):
    code = (request.GET.get('code') or '').strip()
    if not code:
        return JsonResponse({'error': 'No code'}, status=400)
    product = Product.objects.filter(is_active=True).filter(
        Q(barcode=code) | Q(sku=code)
    ).first()
    if not product:
        return JsonResponse({'error': 'Not found'}, status=404)
    return JsonResponse({
        'id': product.id,
        'name': product.name,
        'sku': product.sku or '',
        'barcode': product.barcode or '',
        'cost_price': str(product.cost_price or 0),
        'conversion_factor': str(product.conversion_factor),
        'bulk_unit': product.bulk_unit or 'box',
        'retail_unit': product.retail_unit or 'piece',
        'track_batch': product.track_batch,
        'track_expiry': product.track_expiry or product.has_expiry,
        'allow_serial': product.allow_serial,
    })


@login_required
def receipt_print(request, reference_id):
    profile = request.user.userprofile
    if not _inventory_access(profile):
        return redirect('dashboard')
    from inventory.models import PendingDirectReceipt, StockMovement

    lines = list(PendingDirectReceipt.objects.filter(reference_id=reference_id).select_related('product', 'supplier'))
    movements = list(StockMovement.objects.filter(reference_id=reference_id, reference_type='DirectReceiving'))
    return render(request, 'inventory/operations/receipt_print.html', {
        'reference_id': reference_id,
        'lines': lines,
        'movements': movements,
        'printed_at': timezone.now(),
        'profile': profile,
    })
