from django.contrib import admin
from .models import Business, SaleTax


class SaleTaxInline(admin.TabularInline):
    model = SaleTax
    extra = 0
    readonly_fields = ('tax_name', 'tax_rate', 'tax_amount', 'tax_category')
    can_delete = False


@admin.register(Business)
class BusinessAdmin(admin.ModelAdmin):
    list_display = ('name', 'vat_registered', 'tin_number', 'prices_tax_inclusive')
    list_filter = ('vat_registered', 'prices_tax_inclusive')


@admin.register(SaleTax)
class SaleTaxAdmin(admin.ModelAdmin):
    list_display = ('sale', 'tax_name', 'tax_category', 'tax_rate', 'tax_amount')
    list_filter = ('tax_name', 'tax_category')
    search_fields = ('sale__invoice_number', 'tax_name')
