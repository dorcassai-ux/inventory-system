from django.conf import settings


def manager_sidebar_context(request):
    """Expose business VAT flag and mini-shop mode for templates."""
    vat_registered = False
    try:
        from sales.models import Business
        business = Business.objects.order_by('id').first()
        if business:
            vat_registered = business.vat_registered
    except Exception:
        pass
    return {
        'business_vat_registered': vat_registered,
        'mini_shop_mode': getattr(settings, 'MINI_SHOP_MODE', True),
    }
