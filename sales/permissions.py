"""Role guards for sales/POS and related documents."""

from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect


def can_operate_pos(profile):
    """Sales staff always; store manager in mini-shop mode (owner can ring sales)."""
    if not profile:
        return False
    if profile.is_sales:
        return True
    if getattr(settings, 'MINI_SHOP_MODE', True) and profile.is_manager:
        return True
    return False


def _wants_json(request):
    return (
        request.method == 'POST'
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in (request.headers.get('Accept') or '')
        or (request.path or '').startswith('/sales/pos/')
    )


def _deny(request, message, status=403):
    if _wants_json(request):
        return JsonResponse({'success': False, 'error': message}, status=status)
    messages.error(request, message)
    return redirect('dashboard')


def sales_staff_required(view_func):
    """Cashier-only pages (not manager override)."""

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not profile or not profile.is_sales:
            return _deny(request, 'This area is for sales staff only.')
        return view_func(request, *args, **kwargs)

    return wrapper


def pos_operator_required(view_func):
    """POS register and cart APIs — sales staff or manager (mini shop)."""

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not can_operate_pos(profile):
            return _deny(request, 'POS is for sales staff and the store manager only.')
        return view_func(request, *args, **kwargs)

    return wrapper


def sales_or_manager_required(view_func):
    """Sales pages managers may oversee (returns list, receipts)."""

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not profile or not (profile.is_sales or profile.is_manager or profile.is_admin):
            return _deny(request, 'You do not have permission to access this page.')
        return view_func(request, *args, **kwargs)

    return wrapper


def manager_backoffice_required(view_func):
    """Back-office reports — manager/admin only in mini shop."""

    @login_required
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not profile or not (profile.is_manager or profile.is_admin):
            return _deny(request, 'Reports are available to the store manager only.')
        return view_func(request, *args, **kwargs)

    return wrapper


def user_can_view_sale(user, sale):
    profile = getattr(user, 'userprofile', None)
    if not profile:
        return False
    if profile.is_manager or profile.is_admin:
        return True
    if profile.is_sales and sale.created_by_id == user.id:
        return True
    return False


def user_can_view_return(user, return_trans):
    profile = getattr(user, 'userprofile', None)
    if not profile:
        return False
    if profile.is_manager or profile.is_admin:
        return True
    if profile.is_sales and return_trans.processed_by_id == user.id:
        return True
    if profile.is_sales and return_trans.sale and return_trans.sale.created_by_id == user.id:
        return True
    return False


def user_can_view_customer_account(user, customer):
    profile = getattr(user, 'userprofile', None)
    if not profile:
        return False
    if profile.is_manager or profile.is_admin:
        return True
    return profile.is_sales


def check_credit_limit(customer, credit_limit, additional_credit):
    """
    Return an error message if credit is not allowed, else None.
    credit_limit of 0 means no on-account sales.
    """
    from decimal import Decimal

    additional = Decimal(additional_credit or 0).quantize(Decimal('0.01'))
    if additional <= 0:
        return None
    limit = Decimal(credit_limit or 0).quantize(Decimal('0.01'))
    if limit <= 0:
        return (
            'Customer is not approved for credit. Set a credit limit under '
            'Customers before selling on account.'
        )
    current = Decimal('0')
    if customer is not None:
        current = Decimal(customer.outstanding_balance or 0).quantize(Decimal('0.01'))
    projected = current + additional
    if projected > limit:
        return (
            f'Credit limit exceeded. Limit: GH₵ {limit:.2f}, '
            f'current balance: GH₵ {current:.2f}, '
            f'this sale adds: GH₵ {additional:.2f}.'
        )
    return None
