from django.urls import path
from django.views.generic import RedirectView
from . import views

MM = lambda name: RedirectView.as_view(pattern_name=name, permanent=False, query_string=True)
from . import views_stock
from . import views_products
from . import views_locations
from . import views_break_bulk
from . import views_tracking
from . import views_reports
from . import views_pricing
from . import views_returns
from . import views_smart_pos

urlpatterns = [
    path('', views.index, name='inventory_index'),
    path('manage/', views_stock.inventory_management, name='inventory_management'),
    
    # Product Management - CRUD Operations
    path('products/', views_products.product_list, name='product_list'),
    path('products/create/', views_products.product_create, name='product_create'),
    path('products/<int:product_id>/', views_products.product_detail, name='product_detail'),
    path('products/<int:product_id>/edit/', views_products.product_edit, name='product_edit'),
    path('products/<int:product_id>/delete/', views_products.product_delete, name='product_delete'),
    path('products/<int:product_id>/restore/', views_products.product_restore, name='product_restore'),
    path('products/duplicate-check/', views_products.product_duplicate_check, name='product_duplicate_check'),
    
    # Pricing Setup (Manager workflow)
    path('pricing-setup/', views_pricing.pricing_setup_list, name='pricing_setup_list'),
    path('pricing-setup/<int:product_id>/', views_pricing.pricing_setup, name='pricing_setup'),
    
    # Location Management
    path('locations/', views_locations.location_list, name='location_list'),
    path('locations/create/', views_locations.location_create, name='location_create'),
    path('locations/<int:location_id>/', views_locations.location_detail, name='location_detail'),
    path('locations/<int:location_id>/history/', views_locations.location_history, name='location_history'),
    path('locations/<int:location_id>/edit/', views_locations.location_edit, name='location_edit'),
    
    # Break-Bulk Transfers
    path('break-bulk/', views_break_bulk.break_bulk_list, name='break_bulk_list'),
    path('break-bulk/create/', views_break_bulk.break_bulk_create, name='break_bulk_create'),
    path('break-bulk/<int:transfer_id>/', views_break_bulk.break_bulk_detail, name='break_bulk_detail'),
    path('break-bulk/<int:transfer_id>/complete/', views_break_bulk.break_bulk_complete, name='break_bulk_complete'),
    path('break-bulk/<int:transfer_id>/cancel/', views_break_bulk.break_bulk_cancel, name='break_bulk_cancel'),
    path('api/product/<int:product_id>/conversion/', views_break_bulk.api_product_conversion, name='api_product_conversion'),

    path('returns-damage/', views_returns.returns_and_damage_list, name='returns_damage_list'),
    path('low-stock/', views_stock.low_stock_management, name='low_stock_management'),
    path('low-stock/product/<int:product_id>/locations/', views_stock.product_location_stock, name='product_location_stock'),
    path('manage/product/<int:product_id>/stock-details/', views_stock.product_stock_details, name='product_stock_details'),
    path('manage/product/<int:product_id>/history/', views_stock.inventory_product_history, name='inventory_product_history'),
    path('expiry/', views_stock.expiry_management, name='expiry_management'),
    path('receiving/', views_stock.receiving_management, name='receiving_management'),
    path('receiving/direct/', views_stock.direct_stock_receiving, name='direct_stock_receiving'),
    path('receiving/direct-list/', views_stock.direct_received_list, name='direct_received_list'),
    path('receiving/direct-list/<int:receipt_id>/edit/', views_stock.edit_direct_received, name='edit_direct_received'),
    path('receiving/create/<int:po_id>/', views_stock.create_grn, name='create_grn'),
    path('receiving/received-products/', views_stock.received_products_list, name='received_products_list'),
    path('receiving/received-products/<int:product_id>/update/', views_stock.update_received_product, name='update_received_product'),
    path('receiving/grn-list/', views_stock.grn_list, name='grn_list'),
    path('warehouse/', views_stock.warehouse_management, name='warehouse_management'),
    path('stock-tracking/', views_tracking.stock_tracking, name='stock_tracking'),
    
    # Reports
    path('reports/daily-stock/', views_reports.daily_stock_report, name='daily_stock_report'),
    path('reports/sales-analysis/', views_reports.sales_analysis_report, name='sales_analysis_report'),
    
    path('purchase-orders/', views_stock.purchase_order_list, name='purchase_order_list'),
    path('purchase-orders/create/', views_stock.create_purchase_order, name='create_purchase_order'),
    path('purchase-orders/<int:po_id>/', views_stock.view_purchase_order, name='view_purchase_order'),
    path('purchase-orders/<int:po_id>/edit/', views_stock.edit_purchase_order, name='edit_purchase_order'),

    # Smart Retail & Wholesale APIs
    path('api/subcategories-by-parent/<int:parent_id>/', views_smart_pos.api_subcategories_by_parent, name='api_subcategories_by_parent'),
    path('api/attributes-by-category/<int:category_id>/', views_smart_pos.api_attributes_by_category, name='api_attributes_by_category'),
    path('api/attribute-options/<int:attribute_id>/', views_smart_pos.api_attribute_options, name='api_attribute_options'),
    path('api/sku-preview/', views_smart_pos.api_sku_preview, name='api_sku_preview'),
    path('api/batch-allocation/', views_smart_pos.api_batch_allocation, name='api_batch_allocation'),

    # Legacy /inventory/admin/* -> manager module master data
    path('admin/categories/', MM('mm_admin_category_list'), name='admin_category_list'),
    path('admin/categories/add/', MM('mm_admin_category_add'), name='admin_category_add'),
    path('admin/categories/<int:category_id>/edit/', MM('mm_admin_category_edit'), name='admin_category_edit'),
    path('admin/categories/<int:category_id>/delete/', MM('mm_admin_category_delete'), name='admin_category_delete'),
    path('admin/attributes/', MM('mm_admin_attributes_list'), name='admin_attributes_list'),
    path('admin/attributes/add/', MM('mm_admin_attribute_add_standalone'), name='admin_attribute_add_standalone'),
    path('admin/attributes/<int:attribute_id>/edit/', MM('mm_admin_attribute_edit_standalone'), name='admin_attribute_edit_standalone'),
    path('admin/categories/<int:category_id>/attributes/', MM('mm_admin_category_attributes'), name='admin_category_attributes'),
    path('admin/categories/<int:category_id>/attributes/add/', MM('mm_admin_attribute_add'), name='admin_attribute_add'),
    path('admin/categories/<int:category_id>/attributes/<int:attribute_id>/edit/', MM('mm_admin_attribute_edit'), name='admin_attribute_edit'),
    path('admin/categories/<int:category_id>/attributes/<int:attribute_id>/delete/', MM('mm_admin_attribute_delete'), name='admin_attribute_delete'),
    path('admin/categories/<int:category_id>/attributes/<int:attribute_id>/options/', MM('mm_admin_attribute_options_list'), name='admin_attribute_options_list'),
    path('admin/categories/<int:category_id>/attributes/<int:attribute_id>/options/add/', MM('mm_admin_attribute_option_add'), name='admin_attribute_option_add'),
    path('admin/categories/<int:category_id>/attributes/<int:attribute_id>/options/<int:option_id>/edit/', MM('mm_admin_attribute_option_edit'), name='admin_attribute_option_edit'),
    path('admin/units/', MM('mm_admin_unit_list'), name='admin_unit_list'),
    path('admin/units/add/', MM('mm_admin_unit_add'), name='admin_unit_add'),
    path('admin/units/<int:unit_id>/edit/', MM('mm_admin_unit_edit'), name='admin_unit_edit'),
    path('admin/units/<int:unit_id>/delete/', MM('mm_admin_unit_delete'), name='admin_unit_delete'),
    path('admin/price-lists/', MM('mm_admin_price_list_list'), name='admin_price_list_list'),
    path('admin/price-lists/add/', MM('mm_admin_price_list_add'), name='admin_price_list_add'),
    path('admin/price-lists/<int:price_list_id>/', MM('mm_admin_price_list_view'), name='admin_price_list_view'),
    path('admin/price-lists/<int:price_list_id>/edit/', MM('mm_admin_price_list_edit'), name='admin_price_list_edit'),
    path('admin/price-lists/<int:price_list_id>/delete/', MM('mm_admin_price_list_delete'), name='admin_price_list_delete'),
    path('admin/customer-groups/', MM('mm_admin_customer_group_list'), name='admin_customer_group_list'),
    path('admin/customer-groups/add/', MM('mm_admin_customer_group_add'), name='admin_customer_group_add'),
    path('admin/customer-groups/<int:group_id>/', MM('mm_admin_customer_group_view'), name='admin_customer_group_view'),
    path('admin/customer-groups/<int:group_id>/edit/', MM('mm_admin_customer_group_edit'), name='admin_customer_group_edit'),
    path('admin/customer-groups/<int:group_id>/delete/', MM('mm_admin_customer_group_delete'), name='admin_customer_group_delete'),
    path('admin/locations/', MM('mm_admin_location_list'), name='admin_location_list'),
    path('admin/locations/add/', MM('mm_admin_location_add'), name='admin_location_add'),
    path('admin/locations/<int:location_id>/', MM('mm_admin_location_view'), name='admin_location_view'),
    path('admin/locations/<int:location_id>/history/', MM('mm_admin_location_history'), name='admin_location_history'),
    path('admin/locations/<int:location_id>/edit/', MM('mm_admin_location_edit'), name='admin_location_edit'),
    path('admin/locations/<int:location_id>/delete/', MM('mm_admin_location_delete'), name='admin_location_delete'),
    path('admin/warehouses/add/', MM('mm_admin_warehouse_add'), name='admin_warehouse_add'),
    path('admin/warehouses/<int:warehouse_id>/', MM('mm_admin_warehouse_view'), name='admin_warehouse_view'),
    path('admin/warehouses/<int:warehouse_id>/edit/', MM('mm_admin_warehouse_edit'), name='admin_warehouse_edit'),
    path('admin/warehouses/<int:warehouse_id>/delete/', MM('mm_admin_warehouse_delete'), name='admin_warehouse_delete'),
]
