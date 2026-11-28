from django.contrib import admin
from .models import Tax, PurchaseTax


@admin.register(Tax)
class TaxAdmin(admin.ModelAdmin):
    list_display = ('business', 'name', 'rate', 'category', 'active', 'effective_from', 'valid_to', 'updated_at')
    list_filter = ('active', 'category', 'business')
    search_fields = ('name', 'business__name')


@admin.register(PurchaseTax)
class PurchaseTaxAdmin(admin.ModelAdmin):
    list_display = ('movement', 'business', 'tax_name', 'tax_amount', 'tax_category')
    list_filter = ('tax_category', 'business')
