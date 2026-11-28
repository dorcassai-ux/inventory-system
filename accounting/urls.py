from django.urls import path
from django.views.generic import RedirectView
from . import views
from . import views_categories

MM = lambda name: RedirectView.as_view(pattern_name=name, permanent=False, query_string=True)

urlpatterns = [
    # Legacy /accounting/* -> unified store back office financials
    path('', MM('manager_module_home'), name='accounting_index'),
    path('revenue/', MM('mm_sales_report'), name='revenue_list'),
    path('expenses/', MM('mm_expense_list'), name='expense_list'),
    path('expenses/add/', MM('mm_expense_add'), name='expense_add'),
    path('expenses/<int:expense_id>/edit/', MM('mm_expense_list'), name='expense_edit'),
    path('expenses/<int:expense_id>/approve/', MM('mm_expense_list'), name='expense_approve'),
    path('vat-returns/', MM('mm_vat_returns'), name='vat_returns'),
    path('vat-returns/legacy/', MM('mm_vat_returns'), name='vat_legacy_snapshots'),
    path('vat-returns/dashboard/', MM('mm_vat_returns'), name='vat_dashboard'),
    path('gra-tax-compliance/', MM('mm_gra_tax_compliance'), name='gra_tax_compliance'),
    path('vat-returns/generate/', MM('mm_vat_return_generate'), name='vat_return_generate'),
    path('vat-returns/gra/<int:pk>/pdf/', MM('mm_vat_returns'), name='vat_return_pdf'),
    path('vat-returns/gra/<int:pk>/edit/', MM('mm_vat_returns'), name='vat_return_edit'),
    path('vat-returns/gra/<int:pk>/', MM('mm_vat_returns'), name='view_gra_vat_return'),
    path('vat-returns/<int:vat_id>/', MM('mm_vat_returns'), name='view_vat_return'),
    path('purchase-supplier-invoices/', MM('manager_module_home'), name='purchase_supplier_invoices'),
    path('purchase-supplier-invoices/<int:pk>/', MM('manager_module_home'), name='purchase_supplier_invoice_detail'),
    path('calculate-vat/', MM('mm_vat_returns'), name='calculate_vat'),
    path('pl-statement/', MM('mm_pl_statement'), name='pl_statement'),
    path('receivables/', MM('manager_module_home'), name='receivables_aging'),
    path('receivables/allocate/', MM('manager_module_home'), name='payment_allocate'),
    path('payables/', MM('manager_module_home'), name='payables_aging'),
    path('payables/allocate/', MM('manager_module_home'), name='supplier_payment_allocate'),
    path('tax/', MM('mm_tax_management'), name='tax_management'),
    path('tax-on-goods/', MM('mm_tax_management'), name='tax_on_goods'),
    path('tax-on-goods/<int:pk>/edit/', MM('mm_tax_management'), name='tax_rate_edit'),
    path('pos-taxes/', MM('mm_tax_management'), name='pos_sales_taxes'),
    path('pos-taxes/add/', MM('mm_tax_management'), name='pos_tax_add'),
    path('pos-taxes/<int:pk>/edit/', MM('mm_tax_management'), name='pos_tax_edit'),
    path('pos-taxes/<int:pk>/delete/', MM('mm_tax_management'), name='pos_tax_delete'),
    path('expense-categories/', MM('mm_expense_list'), name='expense_categories'),
    path('expense-categories/create/', MM('mm_expense_list'), name='create_expense_category'),
    path('expense-categories/<int:category_id>/edit/', MM('mm_expense_list'), name='edit_expense_category'),
    path('expense-categories/<int:category_id>/delete/', MM('mm_expense_list'), name='delete_expense_category'),
    path('reports/', MM('mm_reports_builder'), name='accounting_reports'),
    path('reports/print/<str:report_type>/', MM('mm_reports_builder'), name='accounting_report_print'),
    path('reports/export/<str:report_type>/', MM('mm_reports_builder'), name='accounting_report_export'),
]
