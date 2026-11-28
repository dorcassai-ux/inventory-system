from django.urls import path
from . import views
from . import views_receipt
from . import views_pos
from . import views_receipts
from . import views_returns
from . import views_cash_drawer

urlpatterns = [
    path('', views.index, name='sales_index'),
    path('pos/', views.pos, name='pos'),
    path('customers/', views.customers, name='customers'),
    path('customers/create/', views.create_customer, name='create_customer'),
    path('customers/<int:customer_id>/', views.view_customer, name='view_customer'),
    path('customers/<int:customer_id>/edit/', views.edit_customer, name='edit_customer'),
    path('customers/<int:customer_id>/payment/', views.process_payment, name='process_payment'),
    path('receipts/payment/<int:receipt_id>/', views.view_payment_receipt, name='view_payment_receipt'),
    path('invoices/', views.invoices, name='invoices'),
    path('invoices/<int:invoice_id>/', views.view_invoice, name='view_invoice'),
    path('returns/', views_returns.returns_list, name='returns'),
    path('returns/start/', views_returns.return_start, name='return_start'),
    path('returns/sale/<int:sale_id>/select-items/', views_returns.return_select_items, name='return_select_items'),
    path('returns/<int:return_id>/authorize/', views_returns.return_authorize, name='return_authorize'),
    path('returns/<int:return_id>/process/', views_returns.return_process, name='return_process'),
    path('returns/<int:return_id>/complete/', views_returns.return_complete, name='return_complete'),
    path('cash-drawer/', views.cash_drawer, name='cash_drawer'),
    path('cash-drawer/open/', views_cash_drawer.open_drawer, name='open_drawer'),
    path('cash-drawer/status/', views_cash_drawer.drawer_status, name='drawer_status'),
    path('cash-drawer/close/', views_cash_drawer.close_drawer, name='close_drawer'),
    path('cash-drawer/drop/', views_cash_drawer.cash_drop, name='cash_drop'),
    path('cash-drawer/paid-out/', views_cash_drawer.paid_out, name='paid_out'),
    path('loyalty/', views.loyalty, name='loyalty'),
    path('process-sale/', views.process_sale, name='process_sale'),
    
    # POS Cart Operations
    path('pos/products/', views_pos.pos_products_search, name='pos_products_search'),
    path('pos/add-to-cart/', views_pos.add_to_cart, name='add_to_cart'),
    path('pos/remove-from-cart/<int:item_id>/', views_pos.remove_from_cart, name='remove_from_cart'),
    path('pos/clear-cart/', views_pos.clear_cart, name='clear_cart'),
    path('pos/update-storage-location/', views_pos.update_cart_storage_location, name='update_cart_storage_location'),
    path('pos/complete-sale/', views_pos.complete_sale, name='complete_sale'),
    path('pos/checkout-preview/', views_pos.pos_checkout_preview, name='pos_checkout_preview'),
    path('pos/save-draft/', views_pos.save_draft, name='save_draft'),
    path('pos/drafts/', views_pos.list_drafts, name='list_drafts'),
    path('pos/drafts/<str:draft_id>/resume/', views_pos.resume_draft, name='resume_draft'),
    path('pos/drafts/<str:draft_id>/delete/', views_pos.delete_draft, name='delete_draft'),
    
    # Receipt generation (old)
    path('receipt/<int:sale_id>/', views_receipt.generate_receipt, name='generate_receipt'),
    path('receipt/<int:sale_id>/print/', views_receipt.print_receipt, name='print_receipt'),
    path('receipt/<int:sale_id>/pdf/', views_receipt.receipt_pdf, name='receipt_pdf'),
    
    # New receipt/invoice generation
    path('receipts/sale/<int:sale_id>/', views_receipts.generate_sale_receipt, name='generate_sale_receipt'),
    path('receipts/<int:receipt_id>/print/', views_receipts.print_receipt, name='print_receipt_new'),
    path('invoices/sale/<int:sale_id>/', views_receipts.generate_invoice, name='generate_invoice'),
    path('receipts/return/<int:return_id>/', views_receipts.generate_return_receipt, name='generate_return_receipt'),
    path('credit-notes/<int:return_id>/', views_receipts.generate_credit_note, name='generate_credit_note'),
    path('receipts/payment/customer/<int:customer_id>/', views_receipts.generate_payment_receipt, name='generate_payment_receipt'),
    path('statements/<int:customer_id>/', views_receipts.generate_customer_statement, name='generate_customer_statement'),
]
