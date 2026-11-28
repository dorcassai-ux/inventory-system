"""Mini-shop mode: one back-office interface at /manager-module/ (admin + manager + accountant)."""

from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect


def mini_shop_mode_enabled():
    return getattr(settings, 'MINI_SHOP_MODE', True)


def _backoffice_profile(profile):
    return bool(profile and getattr(profile, 'has_shop_backoffice', False))


def redirect_backoffice(request, target_url_name):
    """Redirect back-office users to the unified store interface, else None."""
    if not mini_shop_mode_enabled():
        return None
    if _backoffice_profile(getattr(request.user, 'userprofile', None)):
        return redirect(target_url_name)
    return None


def redirect_backoffice_preserve_query(request, target_url_name):
    """Redirect back-office users, keeping query string."""
    if not mini_shop_mode_enabled():
        return None
    if not _backoffice_profile(getattr(request.user, 'userprofile', None)):
        return None
    from django.urls import reverse
    qs = request.META.get('QUERY_STRING', '')
    url = reverse(target_url_name)
    if qs:
        url = f'{url}?{qs}'
    return redirect(url)


# Backward-compatible aliases
redirect_manager = redirect_backoffice
redirect_manager_preserve_query = redirect_backoffice_preserve_query


def redirect_enterprise_screen(request, target_url_name='manager_module_home'):
    """Redirect back-office users away from enterprise-only screens."""
    return redirect_backoffice(request, target_url_name)


def redirect_po_disabled(request):
    """PO/GRN workflow is optional in mini shop — use direct receive instead."""
    if not mini_shop_mode_enabled():
        return None
    profile = getattr(request.user, 'userprofile', None)
    if profile and (profile.has_shop_backoffice or profile.can_manage_inventory or profile.is_stock_keeper):
        messages.info(
            request,
            'Purchase orders are not used in mini shop mode. Use Receive stock to record deliveries.',
        )
        if profile.has_shop_backoffice:
            return redirect('mm_direct_stock_receiving')
        return redirect('direct_stock_receiving')
    return None


def redirect_direct_receipts_queue(request):
    """Back office auto-approves on receive — no separate approval queue in mini shop."""
    if not mini_shop_mode_enabled():
        return None
    profile = getattr(request.user, 'userprofile', None)
    if profile and (profile.has_shop_backoffice or profile.can_manage_inventory or profile.is_stock_keeper):
        messages.info(
            request,
            'Stock is applied when you save a receipt. No approval queue is needed.',
        )
        if profile.has_shop_backoffice:
            return redirect('mm_direct_stock_receiving')
        return redirect('direct_stock_receiving')
    return None


def redirect_legacy_accounting(request, target_url_name):
    """Redirect back-office users hitting /accounting/* to store financials routes."""
    if not mini_shop_mode_enabled():
        return None
    if not (request.path or '').startswith('/accounting/'):
        return None
    return redirect_backoffice_preserve_query(request, target_url_name)


def redirect_legacy_manager_path(request, target_url_name):
    """Redirect back-office users hitting /manager/* legacy paths."""
    if not mini_shop_mode_enabled():
        return None
    path = request.path or ''
    if not (path.startswith('/manager/') or path == '/manager'):
        return None
    return redirect_backoffice_preserve_query(request, target_url_name)


def mini_shop_receive_url_name(profile):
    """Canonical receive-stock URL for back-office users in mini shop mode."""
    if profile and profile.has_shop_backoffice:
        return 'mm_direct_stock_receiving'
    return 'direct_stock_receiving'
