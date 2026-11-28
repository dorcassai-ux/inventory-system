from typing import cast

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib import messages
from django.forms import ModelChoiceField
from django.db import transaction
from django.db.models import Sum, Count, F, Q, Avg
from django.core.paginator import Paginator
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from datetime import date, timedelta
from decimal import Decimal
import csv
from .models import KPIDefinition, SalesTarget, Promotion, StaffSchedule, Attendance
from .forms_manager import KPIConfigForm, SalesTargetForm, PromotionForm, StaffScheduleForm, BulkPricingForm
from sales.models import Sale, SaleItem, Customer, CreditApplication
from inventory.models import Product, Category, Supplier, StockBatch


def _set_model_choice_queryset(form, field_name: str, queryset) -> None:
    cast(ModelChoiceField, form.fields[field_name]).queryset = queryset


def _sale_payment_label(sale: Sale) -> str:
    return dict(Sale.PAYMENT_METHODS).get(sale.payment_method, sale.payment_method) or ''


def _sale_status_label(sale: Sale) -> str:
    return dict(Sale.STATUS_CHOICES).get(sale.status, sale.status) or ''


@login_required
def manager_index(request):
    """Simplified Manager module home with grouped sections."""
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'manager_module_home')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    # Keep this page intentionally simple: only lightweight stats.
    today = date.today()
    month_start = today.replace(day=1)
    monthly_sales = Sale.objects.filter(
        sale_date__date__gte=month_start,
        status='completed'
    ).aggregate(total=Sum('total_amount'))['total'] or 0
    pending_credits = CreditApplication.objects.filter(status='pending').count()
    low_stock_count = 0
    try:
        from inventory.views_stock import get_low_stock_count
        low_stock_count = get_low_stock_count()
    except Exception:
        pass

    context = {
        'profile': profile,
        'monthly_sales': monthly_sales,
        'low_stock_count': low_stock_count,
        'pending_credits': pending_credits,
    }
    return render(request, 'core/manager/index.html', context)

@login_required
def kpis_dashboard(request):
    """KPI Dashboard for Manager"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get all KPIs
    kpis = KPIDefinition.objects.all()
    
    # Calculate actual values for each KPI
    kpi_data = []
    today = date.today()
    this_month_start = today.replace(day=1)
    
    for kpi in kpis:
        actual_value = 0
        # Calculate based on KPI name/type
        kpi_name_lower = kpi.name.lower()
        if 'sales' in kpi_name_lower or 'revenue' in kpi_name_lower:
            actual_value = float(Sale.objects.filter(
                sale_date__gte=this_month_start,
                status='completed'
            ).aggregate(total=Sum('total_amount'))['total'] or 0)
        elif 'customer' in kpi_name_lower:
            actual_value = float(Customer.objects.count())
        elif 'inventory' in kpi_name_lower or 'product' in kpi_name_lower:
            actual_value = float(Product.objects.filter(is_active=True).count())
        elif 'order' in kpi_name_lower:
            actual_value = float(Sale.objects.filter(
                sale_date__gte=this_month_start
            ).count())
        else:
            # Default calculation
            actual_value = 0
        
        achievement = (actual_value / kpi.target_value * 100) if kpi.target_value > 0 else 0
        status = 'achieved' if achievement >= 100 else 'below_target'
        
        kpi_data.append({
            'kpi': kpi,
            'actual_value': actual_value,
            'target_value': kpi.target_value,
            'achievement': achievement,
            'status': status
        })
    
    context = {
        'kpi_data': kpi_data,
        'profile': profile,
    }
    return render(request, 'core/kpis_dashboard.html', context)

@login_required
def kpi_config(request):
    """KPI Configuration"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    kpis = KPIDefinition.objects.all()
    
    if request.method == 'POST':
        kpi_id = request.POST.get('kpi_id')
        if kpi_id:
            kpi = get_object_or_404(KPIDefinition, id=kpi_id)
            form = KPIConfigForm(request.POST, instance=kpi)
        else:
            form = KPIConfigForm(request.POST)
        
        if form.is_valid():
            form.save()
            messages.success(request, 'KPI saved successfully!')
            return redirect('kpi_config')
    else:
        form = KPIConfigForm()
    
    context = {
        'kpis': kpis,
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/kpi_config.html', context)

@login_required
def sales_targets(request):
    """Sales Targets Management"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    today = date.today()
    targets = SalesTarget.objects.all().order_by('-target_date')
    
    # Calculate achievement for each target
    for target in targets:
        if target.period_type == 'daily':
            sales = Sale.objects.filter(
                sale_date__date=target.target_date,
                status='completed'
            ).aggregate(total=Sum('total_amount'))['total'] or 0
        elif target.period_type == 'weekly':
            week_start = target.target_date - timedelta(days=target.target_date.weekday())
            week_end = week_start + timedelta(days=6)
            sales = Sale.objects.filter(
                sale_date__date__gte=week_start,
                sale_date__date__lte=week_end,
                status='completed'
            ).aggregate(total=Sum('total_amount'))['total'] or 0
        else:  # monthly
            month_start = target.target_date.replace(day=1)
            if target.target_date.month == 12:
                month_end = date(target.target_date.year + 1, 1, 1) - timedelta(days=1)
            else:
                month_end = date(target.target_date.year, target.target_date.month + 1, 1) - timedelta(days=1)
            sales = Sale.objects.filter(
                sale_date__date__gte=month_start,
                sale_date__date__lte=month_end,
                status='completed'
            ).aggregate(total=Sum('total_amount'))['total'] or 0
        
        target.achieved_amount = sales
    
    if request.method == 'POST':
        target_id = request.POST.get('target_id')
        if target_id:
            target = get_object_or_404(SalesTarget, id=target_id)
            form = SalesTargetForm(request.POST, instance=target)
        else:
            form = SalesTargetForm(request.POST)
        
        if form.is_valid():
            form.save()
            messages.success(request, 'Sales target saved successfully!')
            return redirect('sales_targets')
    else:
        form = SalesTargetForm()
    
    context = {
        'targets': targets,
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/sales_targets.html', context)

@login_required
def promotions(request):
    """Promotions Management"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    today = date.today()
    promotions_list = Promotion.objects.all().order_by('-start_date')
    
    if request.method == 'POST':
        promo_id = request.POST.get('promo_id')
        if promo_id:
            promo = get_object_or_404(Promotion, id=promo_id)
            form = PromotionForm(request.POST, instance=promo)
        else:
            form = PromotionForm(request.POST)
        
        if form.is_valid():
            form.save()
            messages.success(request, 'Promotion saved successfully!')
            return redirect('promotions')
    else:
        form = PromotionForm()
    
    context = {
        'promotions': promotions_list,
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/promotions.html', context)

@login_required
def staff_schedule(request):
    """Staff Schedule Management"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    today = date.today()
    
    # Handle week navigation via query parameter
    week_param = request.GET.get('week')
    if week_param:
        try:
            week_start = date.fromisoformat(week_param)
            # Ensure it's a Monday
            week_start = week_start - timedelta(days=week_start.weekday())
        except (ValueError, TypeError):
            week_start = today - timedelta(days=today.weekday())
    else:
        # Get current week (Monday)
        week_start = today - timedelta(days=today.weekday())
    
    week_end = week_start + timedelta(days=6)
    
    # Calculate previous and next week dates for navigation
    prev_week = week_start - timedelta(days=7)
    next_week = week_start + timedelta(days=7)
    
    schedules = StaffSchedule.objects.filter(
        shift_date__gte=week_start,
        shift_date__lte=week_end
    ).select_related('staff').order_by('shift_date', 'shift_start')
    
    staff_list = User.objects.filter(is_active=True, userprofile__role__in=['sales', 'stock_keeper'])
    
    if request.method == 'POST':
        schedule_id = request.POST.get('schedule_id')
        if schedule_id:
            schedule = get_object_or_404(StaffSchedule, id=schedule_id)
            form = StaffScheduleForm(request.POST, instance=schedule)
        else:
            form = StaffScheduleForm(request.POST)
        
        if form.is_valid():
            schedule = form.save(commit=False)
            schedule.created_by = request.user
            schedule.save()
            messages.success(request, 'Schedule saved successfully!')
            return redirect('staff_schedule')
    else:
        form = StaffScheduleForm()
    
    # Group schedules by date and staff
    schedule_dict = {}
    for schedule in schedules:
        date_key = schedule.shift_date.isoformat()
        if date_key not in schedule_dict:
            schedule_dict[date_key] = {}
        if schedule.staff.id not in schedule_dict[date_key]:
            schedule_dict[date_key][schedule.staff.id] = []
        schedule_dict[date_key][schedule.staff.id].append(schedule)
    
    # Generate week days for display
    week_days = []
    current_date = week_start
    while current_date <= week_end:
        week_days.append(current_date)
        current_date += timedelta(days=1)
    
    context = {
        'schedules': schedules,
        'schedule_dict': schedule_dict,
        'staff_list': staff_list,
        'week_start': week_start,
        'week_end': week_end,
        'week_days': week_days,
        'prev_week': prev_week,
        'next_week': next_week,
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/staff_schedule.html', context)

@login_required
def pricing_management(request):
    """Pricing Management"""
    from core.mini_shop import redirect_enterprise_screen
    resp = redirect_enterprise_screen(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'edit_price':
            product_id = request.POST.get('product_id')
            if product_id:
                product = get_object_or_404(Product, id=product_id)
                try:
                    from inventory.services import PricingService
                    product.cost_price = Decimal(request.POST.get('cost_price', 0) or 0)
                    product.save(update_fields=['cost_price'])
                    PricingService.set_product_prices(
                        product,
                        Decimal(request.POST.get('retail_price', 0) or 0),
                        Decimal(request.POST.get('wholesale_price', 0) or 0),
                    )
                    messages.success(request, f'Prices updated for {product.name}.')
                except (ValueError, TypeError):
                    messages.error(request, 'Invalid price values.')
            return redirect('pricing_management')
        
        form = BulkPricingForm(request.POST)
        if form.is_valid():
            selected_products = form.cleaned_data.get('products') or []
            price_change_type = form.cleaned_data.get('price_change_type')
            price_change_value = form.cleaned_data.get('price_change_value')
            updated_count = 0
            from inventory.services import PricingService
            for product in selected_products:
                if price_change_value is None:
                    continue
                if price_change_type == 'percentage':
                    new_retail = product.retail_price * (1 + price_change_value / 100)
                else:
                    new_retail = price_change_value
                PricingService.set_product_prices(product, new_retail, product.wholesale_price)
                updated_count += 1
            messages.success(request, f'{updated_count} products updated successfully!')
            return redirect('pricing_management')
    else:
        form = BulkPricingForm()
    
    products = Product.objects.all().order_by('name')
    context = {
        'products': products,
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/pricing_management.html', context)

@login_required
def supplier_management(request):
    """Supplier Management - Manager/Owner only (Full access with add/edit/delete)"""
    from core.mini_shop import redirect_manager_preserve_query
    from manager_module.utils import is_manager_module_request
    if not is_manager_module_request(request):
        resp = redirect_manager_preserve_query(request, 'mm_suppliers')
        if resp:
            return resp
    from inventory.forms import SupplierForm
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    edit_supplier_id = request.GET.get('edit')
    if edit_supplier_id:
        edit_supplier = get_object_or_404(Supplier, id=edit_supplier_id)
        form = SupplierForm(instance=edit_supplier)
    else:
        form = SupplierForm()
    if request.method == 'POST':
        supplier_id = request.POST.get('supplier_id')
        if supplier_id:
            sup = get_object_or_404(Supplier, id=supplier_id)
            form = SupplierForm(request.POST, instance=sup)
        else:
            form = SupplierForm(request.POST)
        if form.is_valid():
            instance = form.save(commit=False)
            if not supplier_id:
                # New supplier: auto-generate unique supplier_number (e.g. SUP0001, SUP0002)
                import re
                from django.db import IntegrityError
                existing = Supplier.objects.exclude(supplier_number__isnull=True).exclude(supplier_number='').values_list('supplier_number', flat=True)
                nums = []
                for sn in existing:
                    m = re.match(r'^SUP\s*(\d+)$', (sn or '').strip(), re.I)
                    if m:
                        nums.append(int(m.group(1)))
                next_num = (max(nums) + 1) if nums else 1
                for _ in range(100):  # Retry if collision
                    instance.supplier_number = 'SUP{:04d}'.format(next_num)
                    try:
                        instance.save()
                        break
                    except IntegrityError:
                        next_num += 1
                else:
                    messages.error(request, 'Could not generate unique supplier ID. Please try again.')
                    search = request.GET.get('search', '').strip()
                    show_archived = request.GET.get('archived') == '1'
                    suppliers = Supplier.objects.filter(is_archived=show_archived).order_by('name')
                    if search:
                        suppliers = suppliers.filter(
                            Q(name__icontains=search) |
                            Q(contact_person__icontains=search) |
                            Q(phone__icontains=search) |
                            Q(alternate_phone__icontains=search) |
                            Q(email__icontains=search) |
                            Q(supplier_number__icontains=search)
                        )
                    return render(request, 'core/supplier_management.html', {
                        'suppliers': suppliers,
                        'profile': profile,
                        'can_edit': True,
                        'form': form,
                        'edit_supplier_id': edit_supplier_id,
                        'search': search,
                        'show_archived': show_archived,
                    })
            else:
                instance.save()
            messages.success(request, 'Supplier saved successfully.')
            from manager_module.utils import manager_suppliers_url
            return redirect(manager_suppliers_url(request))
    
    from django.db.models import Sum
    search = (request.GET.get('search') or '').strip()
    show_archived = request.GET.get('archived') == '1'
    suppliers = Supplier.objects.filter(is_archived=show_archived).order_by('name')
    if search:
        suppliers = suppliers.filter(
            Q(name__icontains=search) |
            Q(contact_person__icontains=search) |
            Q(phone__icontains=search) |
            Q(alternate_phone__icontains=search) |
            Q(email__icontains=search) |
            Q(supplier_number__icontains=search)
        )
    for supplier in suppliers:
        total_orders = supplier.purchaseorder_set.count()
        completed_orders = supplier.purchaseorder_set.filter(status='received').count()
        supplier.on_time_rate = (completed_orders / total_orders * 100) if total_orders > 0 else 0
        supplier.total_orders = total_orders
        supplier.total_spent = Decimal(
            supplier.purchaseorder_set.aggregate(s=Sum('total_amount'))['s'] or 0
        )
    
    from manager_module.utils import manager_suppliers_url, is_manager_module_request
    suppliers_url = manager_suppliers_url(request)
    context = {
        'suppliers': suppliers,
        'profile': profile,
        'can_edit': True,
        'form': form,
        'edit_supplier_id': edit_supplier_id,
        'search': search,
        'show_archived': show_archived,
        'suppliers_url': suppliers_url,
        'supplier_archive_url': 'mm_supplier_archive' if is_manager_module_request(request) else 'supplier_archive',
        'supplier_restore_url': 'mm_supplier_restore' if is_manager_module_request(request) else 'supplier_restore',
        'supplier_delete_url': 'mm_supplier_delete' if is_manager_module_request(request) else 'supplier_delete',
    }
    return render(request, 'core/supplier_management.html', context)


@login_required
def supplier_archive(request, supplier_id):
    """Archive a supplier (soft delete)."""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')
    sup = get_object_or_404(Supplier, id=supplier_id)
    sup.is_archived = True
    sup.is_active = False
    sup.save()
    messages.success(request, f'Supplier "{sup.name}" has been archived.')
    from manager_module.utils import manager_suppliers_url
    return redirect(manager_suppliers_url(request))


@login_required
def supplier_restore(request, supplier_id):
    """Restore an archived supplier."""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')
    sup = get_object_or_404(Supplier, id=supplier_id, is_archived=True)
    sup.is_archived = False
    sup.is_active = True
    sup.save()
    messages.success(request, f'Supplier "{sup.name}" has been restored.')
    from manager_module.utils import manager_suppliers_url
    return redirect(manager_suppliers_url(request))


@login_required
def supplier_delete(request, supplier_id):
    """Permanently delete a supplier (only if no linked orders)."""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')
    sup = get_object_or_404(Supplier, id=supplier_id)
    from inventory.models import PurchaseOrder
    if sup.purchaseorder_set.exists():
        messages.error(request, f'Cannot delete supplier "{sup.name}" - they have purchase orders. Archive instead.')
        from manager_module.utils import manager_suppliers_url
        return redirect(manager_suppliers_url(request))
    name = sup.name
    sup.delete()
    messages.success(request, f'Supplier "{name}" has been deleted.')
    from manager_module.utils import manager_suppliers_url
    return redirect(manager_suppliers_url(request))

@login_required
def supplier_list_stock(request):
    """Supplier List - Stock Keeper only (Read-only table with filters and pagination)"""
    from django.core.paginator import Paginator
    from django.db.models import Q
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_suppliers')
    if resp:
        return resp

    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    search = request.GET.get('search', '')
    active_only = request.GET.get('active', '1')

    suppliers = Supplier.objects.all().order_by('name')
    if active_only == '1':
        suppliers = suppliers.filter(is_active=True)
    elif active_only == '0':
        suppliers = suppliers.filter(is_active=False)
    if search:
        suppliers = suppliers.filter(
            Q(name__icontains=search) |
            Q(contact_person__icontains=search) |
            Q(phone__icontains=search) |
            Q(email__icontains=search)
        )

    paginator = Paginator(suppliers, 15)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'suppliers': page_obj,
        'page_obj': page_obj,
        'search': search,
        'active_only': active_only,
        'profile': profile,
    }
    return render(request, 'inventory/supplier_list_stock.html', context)

@login_required
def manager_create_purchase_order(request):
    """Create Purchase Order - standalone manager page (manager module)."""
    from core.mini_shop import redirect_po_disabled
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.views_stock import get_create_po_context
    context, po = get_create_po_context(request)
    if context is None:
        messages.error(request, "You don't have permission to create purchase orders.")
        return redirect('manager_purchase_order_list')
    if po is not None:
        return redirect('manager_edit_purchase_order', po_id=po.id)
    return render(request, 'core/manager/create_purchase_order.html', context)

@login_required
def manager_low_stock(request):
    """Low Stock - standalone manager page (manager module)."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_restock')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.views_stock import get_low_stock_context
    context, redirect_resp = get_low_stock_context(request)
    if redirect_resp is not None:
        return redirect_resp
    return render(request, 'core/manager/low_stock.html', context)

@login_required
def manager_purchase_order_list(request):
    """Purchase order list - manager module with filters, pagination, and received details for pending."""
    from core.mini_shop import redirect_po_disabled
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.models import PurchaseOrder, PurchaseOrderItem, Supplier, GoodsReceivingNote, GRNItem
    status_filter = request.GET.get('status', '')
    supplier_filter = request.GET.get('supplier', '')
    # Pending deliveries: ordered, partial, received - with received/damaged summary from GRNs
    pending_pos = PurchaseOrder.objects.filter(
        status__in=['ordered', 'partial', 'received']
    ).select_related('supplier').order_by('-order_date')[:20]
    for po in pending_pos:
        grns = GoodsReceivingNote.objects.filter(purchase_order=po)
        po.grn_count = grns.count()
        agg = GRNItem.objects.filter(grn__purchase_order=po).aggregate(
            accepted=Sum('accepted_quantity'), rejected=Sum('rejected_quantity')
        )
        po.total_received = agg['accepted'] or Decimal('0')
        po.total_damaged_rejected = agg['rejected'] or Decimal('0')
    # Main PO list with filter and pagination
    purchase_orders = PurchaseOrder.objects.select_related('supplier', 'created_by').order_by('-order_date')
    if status_filter:
        purchase_orders = purchase_orders.filter(status=status_filter)
    po_paginator = Paginator(purchase_orders, 15)
    po_page = request.GET.get('po_page', 1)
    po_page_obj = po_paginator.get_page(po_page)
    # Order items with supplier filter and pagination
    order_items = PurchaseOrderItem.objects.select_related(
        'purchase_order', 'purchase_order__supplier', 'product'
    ).order_by('-purchase_order__order_date', 'product__name')
    if supplier_filter:
        order_items = order_items.filter(purchase_order__supplier_id=supplier_filter)
    items_paginator = Paginator(order_items, 20)
    items_page = request.GET.get('items_page', 1)
    items_page_obj = items_paginator.get_page(items_page)
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    context = {
        'purchase_orders': po_page_obj,
        'po_page_obj': po_page_obj,
        'pending_pos': pending_pos,
        'order_items': items_page_obj,
        'items_page_obj': items_page_obj,
        'supplier_filter': supplier_filter,
        'status_filter': status_filter,
        'suppliers': suppliers,
        'profile': profile,
        'read_only': False,
        'can_edit': True,
    }
    return render(request, 'core/manager/purchase_order_list.html', context)

@login_required
def manager_view_purchase_order(request, po_id):
    """View purchase order - manager module (standalone page) with received orders (GRNs) for tracking."""
    from core.mini_shop import redirect_po_disabled
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.models import PurchaseOrder, GoodsReceivingNote
    purchase_order = get_object_or_404(PurchaseOrder, id=po_id)
    po_items = purchase_order.items.all().select_related('product')
    items_with_pending = [{'item': item, 'pending': item.quantity - item.received_quantity} for item in po_items]
    po_grns = GoodsReceivingNote.objects.filter(purchase_order=purchase_order).select_related('received_by').order_by('-received_date')
    context = {
        'purchase_order': purchase_order,
        'po_items': po_items,
        'items_with_pending': items_with_pending,
        'po_grns': po_grns,
        'profile': profile,
        'can_edit': True,
    }
    return render(request, 'core/manager/view_purchase_order.html', context)


@login_required
def manager_direct_received_list(request):
    """Direct received stock (no PO) - manager module. Pending = from PendingDirectReceipt; Approved = from StockMovement."""
    from core.mini_shop import redirect_direct_receipts_queue
    resp = redirect_direct_receipts_queue(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.models import StockMovement, DirectReceiptApproval, PendingDirectReceipt
    from itertools import groupby
    from operator import attrgetter
    search = (request.GET.get('search') or '').strip()
    # Pending: not yet approved (in PendingDirectReceipt, applied_at is null)
    pending_rows = PendingDirectReceipt.objects.filter(
        applied_at__isnull=True
    ).select_related('product', 'to_location', 'received_by').order_by('-created_at')
    if search:
        pending_rows = pending_rows.filter(
            Q(reference_id__icontains=search) |
            Q(product__name__icontains=search) |
            Q(notes__icontains=search)
        )
    pending_rows = list(pending_rows[:500])
    pending_ref_ids = list({r.reference_id for r in pending_rows})
    pending_approvals = {a.reference_id: a for a in DirectReceiptApproval.objects.filter(reference_id__in=pending_ref_ids)}
    pending_by_ref = []
    for ref_id, group in groupby(pending_rows, key=attrgetter('reference_id')):
        approval = pending_approvals.get(ref_id)
        if approval and approval.status == 'rejected':
            continue
        pending_by_ref.append((ref_id, list(group)))
    # Approved: movements created when manager approved
    approved_ref_ids = list(DirectReceiptApproval.objects.filter(status='approved').values_list('reference_id', flat=True))
    approved_movements = StockMovement.objects.filter(
        reference_type='DirectReceiving',
        reference_id__in=approved_ref_ids,
        is_reversed=False
    ).select_related('product', 'to_location', 'created_by').order_by('-created_at')
    if search:
        approved_movements = approved_movements.filter(
            Q(reference_id__icontains=search) |
            Q(product__name__icontains=search) |
            Q(notes__icontains=search)
        )
    movements_list = list(approved_movements[:500])
    ref_ids = list({m.reference_id for m in movements_list})
    approvals = {a.reference_id: a for a in DirectReceiptApproval.objects.filter(reference_id__in=ref_ids)}
    movements_with_status = [(m, approvals.get(m.reference_id)) for m in movements_list]
    context = {
        'pending_by_ref': pending_by_ref,
        'movements_with_status': movements_with_status,
        'profile': profile,
        'search': search,
    }
    return render(request, 'core/manager/direct_received_list.html', context)


@login_required
@transaction.atomic
def manager_direct_received_approve(request, reference_id):
    """Approve direct receipt and post stock to inventory (market-standard)."""
    from core.mini_shop import redirect_direct_receipts_queue
    resp = redirect_direct_receipts_queue(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')
    from inventory.models import DirectReceiptApproval, PendingDirectReceipt
    from inventory.services.receiving_service import approve_and_apply_direct_receipt
    from core.models import AuditLog

    if not PendingDirectReceipt.objects.filter(reference_id=reference_id, applied_at__isnull=True).exists():
        messages.error(request, "Receipt not found or already applied.")
        return redirect('mm_direct_received_list')

    approval = DirectReceiptApproval.objects.filter(reference_id=reference_id).first()
    if approval and approval.status == 'approved':
        messages.info(request, f"Receipt {reference_id} is already approved and applied.")
        return redirect('mm_direct_received_list')
    if approval and approval.status == 'rejected':
        messages.error(request, f"Receipt {reference_id} was rejected and cannot be approved.")
        return redirect('mm_direct_received_list')

    try:
        count = approve_and_apply_direct_receipt(reference_id, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect('mm_direct_received_list')

    AuditLog.objects.create(
        user=request.user,
        action_type='update',
        description=f'Approved and applied direct receipt: {reference_id} ({count} line(s))',
        related_object_type='DirectReceiptApproval',
    )
    messages.success(request, f"Receipt {reference_id} approved. Stock updated ({count} line(s)).")
    return redirect('mm_direct_received_list')


@login_required
def manager_direct_received_reject(request, reference_id):
    """Reject a direct received transaction (suspicious or problem). Pending receipt will not be applied to inventory."""
    from core.mini_shop import redirect_direct_receipts_queue
    resp = redirect_direct_receipts_queue(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission.")
        return redirect('dashboard')
    from inventory.models import DirectReceiptApproval, PendingDirectReceipt
    from django.utils import timezone
    from core.models import AuditLog
    pending = PendingDirectReceipt.objects.filter(
        reference_id=reference_id,
        applied_at__isnull=True
    ).exists()
    if not pending:
        messages.error(request, "Receipt not found or already applied.")
        return redirect('mm_direct_received_list')
    approval, _ = DirectReceiptApproval.objects.get_or_create(
        reference_id=reference_id,
        defaults={'status': 'pending'}
    )
    if approval.status != 'pending':
        from inventory.models import DirectReceiptApproval
        status_label = dict(DirectReceiptApproval.STATUS_CHOICES).get(approval.status, approval.status) or approval.status
        messages.info(request, f"Receipt {reference_id} is already {status_label.lower()}.")
        return redirect('mm_direct_received_list')
    if request.method == 'POST':
        reason = (request.POST.get('rejection_reason') or '').strip()
        now = timezone.now()
        approval.status = 'rejected'
        approval.rejected_by = request.user
        approval.rejected_at = now
        approval.rejection_reason = reason
        approval.save()
        AuditLog.objects.create(
            user=request.user,
            action_type='update',
            description=f'Rejected direct received stock: {reference_id}. Reason: {reason or "Not provided"}',
            related_object_type='DirectReceiptApproval'
        )
        messages.warning(request, f"Receipt {reference_id} has been rejected. It will not be applied to inventory.")
        return redirect('mm_direct_received_list')
    return render(request, 'core/manager/direct_received_reject.html', {
        'reference_id': reference_id,
        'profile': profile,
    })


@login_required
def manager_edit_purchase_order(request, po_id):
    """Edit purchase order and add/remove order items - manager module."""
    from core.mini_shop import redirect_po_disabled
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    from inventory.models import PurchaseOrder, PurchaseOrderItem
    from inventory.forms import PurchaseOrderForm, PurchaseOrderItemForm
    from django.db.models import Sum

    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to edit purchase orders.")
        return redirect('dashboard')
    purchase_order = get_object_or_404(PurchaseOrder, id=po_id)

    form = PurchaseOrderForm(instance=purchase_order)
    item_form = PurchaseOrderItemForm()
    if request.method == 'POST':
        if request.POST.get('add_item'):
            item_form = PurchaseOrderItemForm(request.POST)
            if item_form.is_valid():
                item = item_form.save(commit=False)
                item.purchase_order = purchase_order
                item.received_quantity = Decimal('0')
                item.line_total = item.quantity * item.unit_price
                item.save()
                total = purchase_order.items.aggregate(s=Sum('line_total'))['s'] or Decimal('0')
                purchase_order.total_amount = total
                purchase_order.status = 'ordered'
                purchase_order.save()
                messages.success(request, 'Order item added.')
                return redirect('manager_edit_purchase_order', po_id=po_id)
        elif request.POST.get('remove_item'):
            item_id = request.POST.get('item_id')
            if item_id:
                PurchaseOrderItem.objects.filter(purchase_order=purchase_order, id=item_id).delete()
                total = purchase_order.items.aggregate(s=Sum('line_total'))['s'] or Decimal('0')
                purchase_order.total_amount = total
                purchase_order.save(update_fields=['total_amount'])
                messages.success(request, 'Item removed.')
                return redirect('manager_edit_purchase_order', po_id=po_id)
        elif request.POST.get('edit_item'):
            item_id = request.POST.get('item_id')
            edit_qty = request.POST.get('edit_quantity')
            edit_price = request.POST.get('edit_unit_price')
            if item_id and edit_qty and edit_price:
                try:
                    qty = Decimal(str(edit_qty))
                    price = Decimal(str(edit_price))
                    if qty > 0 and price >= 0:
                        item = PurchaseOrderItem.objects.get(purchase_order=purchase_order, id=item_id)
                        item.quantity = qty
                        item.unit_price = price
                        item.line_total = qty * price
                        item.save()
                        total = purchase_order.items.aggregate(s=Sum('line_total'))['s'] or Decimal('0')
                        purchase_order.total_amount = total
                        purchase_order.save(update_fields=['total_amount'])
                        messages.success(request, 'Order item updated.')
                except (PurchaseOrderItem.DoesNotExist, ValueError):
                    messages.error(request, 'Invalid item or values.')
                return redirect('manager_edit_purchase_order', po_id=po_id)
        else:
            form = PurchaseOrderForm(request.POST, instance=purchase_order)
            if form.is_valid():
                form.save()
                messages.success(request, 'Purchase order updated.')
                return redirect('manager_view_purchase_order', po_id=po_id)
    else:
        form = PurchaseOrderForm(instance=purchase_order)
        item_form = PurchaseOrderItemForm()

    po_items = purchase_order.items.all().select_related('product')
    context = {
        'purchase_order': purchase_order,
        'po_items': po_items,
        'form': form,
        'item_form': item_form,
        'profile': profile,
        'can_edit': True,
    }
    return render(request, 'core/manager/edit_purchase_order.html', context)


@login_required
def manager_sales_analysis(request):
    """Sales Analysis - standalone manager page with pagination for tables."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_sales_report')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    from inventory.views_reports import get_sales_analysis_context
    context = get_sales_analysis_context(request)
    context['profile'] = profile
    # Paginate daily sales table
    daily_paginator = Paginator(context['daily_sales'], 15)
    context['daily_sales_page'] = daily_paginator.get_page(request.GET.get('daily_page', 1))
    # CSV export
    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')  # UTF-8 BOM for Excel
        response['Content-Disposition'] = f'attachment; filename="sales_analysis_{context["date_from"].isoformat()}_to_{context["date_to"].isoformat()}.csv"'
        w = csv.writer(response)
        w.writerow(['Date', 'Sales Count', 'Total Amount (GH₵)'])
        for d in context['daily_sales']:
            dt = d.get('sale_date__date')
            w.writerow([
                dt.strftime('%Y-%m-%d') if dt else '',
                d.get('count', 0),
                str(d.get('total', 0)),
            ])
        w.writerow([])
        w.writerow(['Summary', 'Value'])
        w.writerow(['Total Sales', str(context.get('total_sales', 0))])
        w.writerow(['Gross Profit', str(context.get('gross_profit', 0))])
        w.writerow(['Margin %', str(context.get('margin_percentage', 0))])
        return response
    return render(request, 'core/manager/sales_analysis.html', context)

@login_required
def reports_builder(request):
    """Reports Builder"""
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'reports_index')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Report templates linking to existing reports (fixes "sales report" errors from missing report_templates)
    report_templates = [
        {'name': 'Sales Analysis', 'description': 'Sales performance by period, product, and category', 'type': 'sales_analysis', 'url_name': 'manager_sales_analysis'},
        {'name': 'Daily Stock', 'description': 'Current stock levels and movements', 'type': 'daily_stock', 'url_name': 'daily_stock_report'},
        {'name': 'Sales Records', 'description': 'Paginated sales records with filters', 'type': 'sales_records', 'url_name': 'manager_sales_records'},
        {'name': 'Profit & Loss', 'description': 'Revenue, COGS, and gross profit', 'type': 'profit_loss', 'url_name': 'mm_pl_statement'},
    ]
    # Report records: optional type + filters for populated table with export/print
    report_type = request.GET.get('report_type', '')
    date_from_r = request.GET.get('date_from_r', '')
    date_to_r = request.GET.get('date_to_r', '')
    sales_report_records: list[Sale] = []
    products_report_records: list[Product] = []
    if report_type == 'sales':
        qs = Sale.objects.all().select_related('customer', 'created_by').order_by('-sale_date')
        if date_from_r:
            try:
                qs = qs.filter(sale_date__date__gte=date.fromisoformat(date_from_r))
            except ValueError:
                pass
        if date_to_r:
            try:
                qs = qs.filter(sale_date__date__lte=date.fromisoformat(date_to_r))
            except ValueError:
                pass
        sales_report_records = list(qs[:500])  # cap for display
    elif report_type == 'products':
        products_report_records = list(
            Product.objects.filter(is_active=True).select_related('category', 'supplier').order_by('name')[:500]
        )
    report_records = sales_report_records or products_report_records
    
    # Export CSV (Excel-compatible: UTF-8 BOM, date format YYYY-MM-DD HH:MM)
    if request.GET.get('export') == 'csv' and report_type and report_records:
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')  # UTF-8 BOM for Excel
        response['Content-Disposition'] = f'attachment; filename="report_{report_type}_{date.today().isoformat()}.csv"'
        writer = csv.writer(response)
        if report_type == 'sales':
            writer.writerow(['Date', 'Invoice', 'Customer', 'Amount', 'Payment', 'Status', 'Cashier'])
            for s in sales_report_records:
                dt_str = s.sale_date.strftime('%Y-%m-%d %H:%M') if s.sale_date else ''
                writer.writerow([
                    dt_str,
                    s.invoice_number,
                    s.customer.name if s.customer else (s.customer_name or ''),
                    s.total_amount,
                    _sale_payment_label(s),
                    _sale_status_label(s),
                    s.created_by.get_full_name() or s.created_by.username if s.created_by else '',
                ])
        elif report_type == 'products':
            writer.writerow(['Name', 'SKU', 'Category', 'Supplier', 'Cost', 'Retail Price', 'Current Stock'])
            for p in products_report_records:
                writer.writerow([
                    p.name,
                    p.sku or '',
                    p.category.name if p.category else '',
                    p.supplier.name if p.supplier else '',
                    p.cost_price,
                    p.retail_price,
                    p.current_stock,
                ])
        return response
    
    context = {
        'profile': profile,
        'report_templates': report_templates,
        'report_type': report_type,
        'date_from_r': date_from_r,
        'date_to_r': date_to_r,
        'report_records': report_records,
    }
    return render(request, 'core/reports_builder.html', context)


@login_required
def manager_profit_loss(request):
    """Profit and Loss view for Manager (revenue, COGS, expenses, gross/operating/net profit)."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_pl_statement')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    date_from = request.GET.get('date_from', (date.today() - timedelta(days=30)).isoformat())
    date_to = request.GET.get('date_to', date.today().isoformat())
    try:
        date_from = date.fromisoformat(date_from)
        date_to = date.fromisoformat(date_to)
    except (ValueError, TypeError):
        date_from = date.today() - timedelta(days=30)
        date_to = date.today()
    
    sales = Sale.objects.filter(
        sale_date__date__gte=date_from,
        sale_date__date__lte=date_to,
        status='completed'
    )
    total_revenue = sales.aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    sales_count = sales.count()
    avg_sale = (total_revenue / sales_count) if sales_count else Decimal('0')
    
    cogs = Decimal('0')
    for item in SaleItem.objects.filter(sale__in=sales).select_related('product'):
        if item.unit_type == 'bulk':
            cogs += (item.quantity_bulk or 0) * (item.product.cost_price or 0)
        else:
            cf = item.product.conversion_factor or Decimal('1')
            cost_per_piece = Decimal(item.product.cost_price or 0) / Decimal(cf)
            cogs += Decimal(item.quantity_retail or 0) * cost_per_piece
    gross_profit = total_revenue - cogs
    margin_pct = (gross_profit / total_revenue * 100) if total_revenue else Decimal('0')
    
    operating_expenses = Decimal('0')
    expense_breakdown = []
    try:
        from accounting.models import Expense
        expenses_qs = Expense.objects.filter(
            expense_date__gte=date_from,
            expense_date__lte=date_to
        ).select_related('category')
        operating_expenses = expenses_qs.aggregate(t=Sum('amount'))['t'] or Decimal('0')
        expense_breakdown = list(
            expenses_qs.values('category__name').annotate(total=Sum('amount')).order_by('-total')
        )
    except Exception:
        pass
    
    operating_profit = gross_profit - operating_expenses
    operating_margin_pct = (operating_profit / total_revenue * 100) if total_revenue else Decimal('0')
    net_profit = operating_profit
    net_margin_pct = (net_profit / total_revenue * 100) if total_revenue else Decimal('0')
    
    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')
        response['Content-Disposition'] = f'attachment; filename="profit_loss_{date_from.isoformat()}_to_{date_to.isoformat()}.csv"'
        w = csv.writer(response)
        w.writerow(['Profit & Loss Summary', date_from.isoformat(), 'to', date_to.isoformat()])
        w.writerow([])
        w.writerow(['Metric', 'Value (GH₵)'])
        w.writerow(['Total Revenue', str(total_revenue)])
        w.writerow(['Cost of Goods Sold', str(cogs)])
        w.writerow(['Gross Profit', str(gross_profit)])
        w.writerow(['Gross Margin %', str(margin_pct)])
        w.writerow(['Operating Expenses', str(operating_expenses)])
        w.writerow(['Operating Profit', str(operating_profit)])
        w.writerow(['Operating Margin %', str(operating_margin_pct)])
        w.writerow(['Net Profit', str(net_profit)])
        w.writerow(['Net Margin %', str(net_margin_pct)])
        return response
    
    context = {
        'profile': profile,
        'date_from': date_from,
        'date_to': date_to,
        'total_revenue': total_revenue,
        'sales_count': sales_count,
        'avg_sale': avg_sale,
        'cogs': cogs,
        'gross_profit': gross_profit,
        'margin_pct': margin_pct,
        'operating_expenses': operating_expenses,
        'expense_breakdown': expense_breakdown,
        'operating_profit': operating_profit,
        'operating_margin_pct': operating_margin_pct,
        'net_profit': net_profit,
        'net_margin_pct': net_margin_pct,
    }
    return render(request, 'core/manager/profit_loss.html', context)


@login_required
def manager_sales_records(request):
    """Sales records list with pagination and filters for Manager."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_sales_report')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    status_filter = request.GET.get('status', '')
    cashier = request.GET.get('cashier', '')
    search = request.GET.get('search', '').strip()
    
    qs = Sale.objects.all().select_related('customer', 'created_by').order_by('-sale_date')
    
    if date_from:
        try:
            qs = qs.filter(sale_date__date__gte=date.fromisoformat(date_from))
        except ValueError:
            pass
    if date_to:
        try:
            qs = qs.filter(sale_date__date__lte=date.fromisoformat(date_to))
        except ValueError:
            pass
    if status_filter:
        qs = qs.filter(status=status_filter)
    if cashier:
        qs = qs.filter(created_by_id=cashier)
    if search:
        qs = qs.filter(
            Q(invoice_number__icontains=search) |
            Q(customer_name__icontains=search) |
            Q(customer__name__icontains=search)
        )
    
    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')  # UTF-8 BOM for Excel
        response['Content-Disposition'] = 'attachment; filename="sales_records.csv"'
        w = csv.writer(response)
        w.writerow(['Date', 'Invoice', 'Customer', 'Amount', 'Payment', 'Status', 'Cashier'])
        for sale in qs[:5000]:
            cust = sale.customer.name if sale.customer else (sale.customer_name or '—')
            dt_str = sale.sale_date.strftime('%Y-%m-%d %H:%M') if sale.sale_date else ''
            w.writerow([
                dt_str,
                sale.invoice_number,
                cust,
                str(sale.total_amount),
                _sale_payment_label(sale),
                _sale_status_label(sale),
                sale.created_by.get_full_name() or sale.created_by.username,
            ])
        return response
    
    paginator = Paginator(qs, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    cashiers = User.objects.filter(
        id__in=Sale.objects.values_list('created_by_id', flat=True).distinct()
    ).order_by('username')
    
    # Total inventory value: (current_stock / conversion_factor) * cost_price (no bulk_stock - it's a property)
    from inventory.models import Product
    total_inventory_value = Decimal('0')
    for p in Product.objects.filter(is_active=True).values_list('current_stock', 'cost_price', 'conversion_factor'):
        stock, cost, cf = p[0] or Decimal('0'), p[1] or Decimal('0'), (p[2] or Decimal('1'))
        if cf <= 0:
            cf = Decimal('1')
        bulk_qty = stock / cf
        total_inventory_value += bulk_qty * cost
    
    try:
        cashier_id = int(cashier) if cashier and str(cashier).isdigit() else None
    except (ValueError, TypeError):
        cashier_id = None
    context = {
        'profile': profile,
        'page_obj': page_obj,
        'sales': page_obj,
        'date_from': date_from,
        'date_to': date_to,
        'status_filter': status_filter,
        'cashier': cashier,
        'cashier_id': cashier_id,
        'search': search,
        'cashiers': cashiers,
        'total_inventory_value': total_inventory_value,
    }
    return render(request, 'core/manager/sales_records.html', context)


@login_required
def manager_inventory_summary(request):
    """Total inventory summary (read-only) for Manager."""
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'mm_inventory_management')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    products = Product.objects.filter(is_active=True)
    # Use DB fields only (bulk_stock is a property): value = (current_stock/conversion_factor)*cost_price
    total_value = Decimal('0')
    for row in Product.objects.filter(is_active=True).values_list('current_stock', 'cost_price', 'conversion_factor'):
        s, c, cf = (row[0] or Decimal('0')), (row[1] or Decimal('0')), (row[2] or Decimal('1'))
        if cf <= 0:
            cf = Decimal('1')
        total_value += (s / cf) * c
    total_products = products.count()
    by_category = []
    for cat in Category.objects.all().order_by('name'):
        cat_products = products.filter(category=cat)
        cat_value = Decimal('0')
        for row in cat_products.values_list('current_stock', 'cost_price', 'conversion_factor'):
            s, c, cf = (row[0] or Decimal('0')), (row[1] or Decimal('0')), (row[2] or Decimal('1'))
            if cf <= 0:
                cf = Decimal('1')
            cat_value += (s / cf) * c
        by_category.append({
            'category': cat,
            'product_count': cat_products.count(),
            'value': cat_value,
        })
    by_category.sort(key=lambda x: x['value'], reverse=True)
    
    context = {
        'profile': profile,
        'total_value': total_value,
        'total_products': total_products,
        'by_category': by_category,
    }
    return render(request, 'core/manager/inventory_summary.html', context)


@login_required
def manager_expired_goods(request):
    """Expired and expiring goods list for Manager with filter and pagination."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_expiry_management')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    search = (request.GET.get('search') or '').strip()
    today = date.today()
    expiry_threshold = today + timedelta(days=30)
    expired_batches = StockBatch.objects.filter(
        expiry_date__lt=today,
        quantity__gt=0
    ).select_related('product').order_by('expiry_date')
    expiring_batches = StockBatch.objects.filter(
        expiry_date__lte=expiry_threshold,
        expiry_date__gte=today,
        quantity__gt=0
    ).select_related('product').order_by('expiry_date')
    if search:
        expired_batches = expired_batches.filter(
            Q(product__name__icontains=search) | Q(batch_number__icontains=search)
        )
        expiring_batches = expiring_batches.filter(
            Q(product__name__icontains=search) | Q(batch_number__icontains=search)
        )
    exp_paginator = Paginator(expired_batches, 15)
    expiring_paginator = Paginator(expiring_batches, 15)
    exp_page = exp_paginator.get_page(request.GET.get('exp_page', 1))
    expiring_page = expiring_paginator.get_page(request.GET.get('expiring_page', 1))
    for b in expiring_page.object_list:
        b.days_to_expiry = (b.expiry_date - today).days
    context = {
        'profile': profile,
        'expired_batches': exp_page,
        'expiring_batches': expiring_page,
        'search': search,
    }
    return render(request, 'core/manager/expired_goods.html', context)


@login_required
def manager_product_list(request):
    """Product list for Manager - add and manage products."""
    from manager_module.utils import is_manager_module_request
    if not is_manager_module_request(request):
        from core.mini_shop import redirect_manager_preserve_query
        resp = redirect_manager_preserve_query(request, 'mm_product_list')
        if resp:
            return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    search = (request.GET.get('search') or '').strip()
    category_id = request.GET.get('category')
    products = Product.objects.filter(is_active=True).select_related('category', 'supplier').order_by('name')
    if search:
        products = products.filter(
            Q(name__icontains=search) |
            Q(sku__icontains=search) |
            Q(barcode__icontains=search)
        )
    if category_id:
        products = products.filter(category_id=category_id)
    products = products[:500]
    categories = Category.objects.all().order_by('name')
    selected_category = int(category_id) if category_id and str(category_id).isdigit() else None
    context = {
        'profile': profile,
        'products': products,
        'categories': categories,
        'search': search,
        'category_id': category_id,
        'selected_category': selected_category,
    }
    return render(request, 'core/manager/product_list.html', context)


@login_required
def manager_product_create(request):
    """Create product - Manager module."""
    from manager_module.utils import is_manager_module_request
    if not is_manager_module_request(request):
        from core.mini_shop import redirect_manager
        resp = redirect_manager(request, 'mm_product_create')
        if resp:
            return resp
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to create products.")
        return redirect('dashboard')
    from inventory.forms import ProductForm
    from core.models import AuditLog
    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save()
            AuditLog.objects.create(
                user=request.user,
                action_type='create',
                related_object_type='Product',
                related_object_id=product.pk,
                description=f'Created product: {product.name}',
            )
            messages.success(request, f'Product "{product.name}" created successfully.')
            from manager_module.utils import manager_products_list_url
            return redirect(manager_products_list_url(request))
    else:
        form = ProductForm()
    _set_model_choice_queryset(
        form, 'supplier', Supplier.objects.filter(is_active=True, is_archived=False).order_by('name')
    )
    categories = Category.objects.all().order_by('name')
    suppliers = Supplier.objects.filter(is_active=True, is_archived=False).order_by('name')
    context = {
        'profile': profile,
        'form': form,
        'categories': categories,
        'suppliers': suppliers,
    }
    return render(request, 'core/manager/product_create.html', context)


@login_required
def manager_product_edit(request, product_id):
    """Edit product - Manager module."""
    from manager_module.utils import is_manager_module_request
    if not is_manager_module_request(request):
        from core.mini_shop import mini_shop_mode_enabled
        profile = request.user.userprofile
        if mini_shop_mode_enabled() and profile.is_manager:
            return redirect('mm_product_edit', product_id=product_id)
    profile = request.user.userprofile
    if not profile.is_manager:
        messages.error(request, "You don't have permission to edit products.")
        return redirect('dashboard')
    from inventory.forms import ProductForm
    from core.models import AuditLog
    product = get_object_or_404(Product, id=product_id)
    if request.method == 'POST':
        form = ProductForm(request.POST, instance=product)
        if form.is_valid():
            form.save()
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                related_object_type='Product',
                related_object_id=product.pk,
                description=f'Updated product: {product.name}',
            )
            messages.success(request, f'Product "{product.name}" updated successfully.')
            from manager_module.utils import manager_products_list_url
            return redirect(manager_products_list_url(request))
    else:
        form = ProductForm(instance=product)
    _set_model_choice_queryset(
        form, 'supplier', Supplier.objects.filter(is_active=True, is_archived=False).order_by('name')
    )
    categories = Category.objects.all().order_by('name')
    suppliers = Supplier.objects.filter(is_active=True, is_archived=False).order_by('name')
    context = {
        'profile': profile,
        'form': form,
        'product': product,
        'categories': categories,
        'suppliers': suppliers,
    }
    return render(request, 'core/manager/product_edit.html', context)
