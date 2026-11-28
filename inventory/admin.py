from django.contrib import admin
from .models import Category, Product, StockBatch

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'description']
    search_fields = ['name']
    list_per_page = 25

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'barcode', 'current_stock', 'min_stock_level', 'retail_price', 'is_active', 'created_at']
    list_filter = ['category', 'is_active', 'retail_unit', 'bulk_unit']
    search_fields = ['name', 'barcode', 'sku', 'description']
    readonly_fields = ['created_at', 'updated_at']
    list_per_page = 50
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'sku', 'barcode', 'category', 'supplier', 'brand', 'description', 'is_active')
        }),
        ('Unit Configuration', {
            'fields': ('retail_unit', 'bulk_unit', 'conversion_factor')
        }),
        ('Pricing', {
            'fields': ('cost_price', 'wholesale_price', 'retail_price', 'wholesale_min_quantity')
        }),
        ('Stock Management', {
            'fields': ('current_stock', 'min_stock_level', 'max_stock_level', 'reorder_point')
        }),
        ('Expiry Management', {
            'fields': ('has_expiry', 'shelf_life_days'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

@admin.register(StockBatch)
class StockBatchAdmin(admin.ModelAdmin):
    list_display = ['product', 'batch_number', 'quantity', 'purchase_price', 'expiry_date', 'received_date', 'is_available']
    list_filter = ['is_available', 'expiry_date', 'received_date']
    search_fields = ['product__name', 'batch_number']
    date_hierarchy = 'expiry_date'
    list_per_page = 50
