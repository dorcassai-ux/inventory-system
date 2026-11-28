from django.urls import path
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect
from django.views.generic import RedirectView
from . import views
from . import views_manager
from sales import views_cash_drawer

MM = lambda name: RedirectView.as_view(pattern_name=name, permanent=False, query_string=True)


def root_redirect(request):
    """Redirect root URL to dashboard if authenticated, otherwise to login"""
    if request.user.is_authenticated:
        profile = getattr(request.user, 'userprofile', None)
        if profile and getattr(profile, 'has_shop_backoffice', False):
            return redirect('manager_module_home')
        if profile and getattr(profile, 'is_sales', False):
            return redirect('sales_index')
        return redirect('dashboard')
    return redirect('login')


def dashboard_inventory_redirect(request):
    """Redirect /dashboard/inventory to inventory (manager-module in mini shop)."""
    from core.mini_shop import redirect_manager, mini_shop_mode_enabled
    if mini_shop_mode_enabled():
        resp = redirect_manager(request, 'mm_inventory_management')
        if resp:
            return resp
    return redirect('inventory_index')


urlpatterns = [
    path('service-worker.js', views.service_worker_js, name='service_worker_js'),
    path('', root_redirect, name='root'),
    path('login/', views.RoleAwareLoginView.as_view(), name='login'),
    path('password-change/', views.BootstrapPasswordChangeView.as_view(), name='password_change'),
    path('password-change/done/', auth_views.PasswordChangeDoneView.as_view(template_name='registration/password_change_done.html'), name='password_change_done'),
    path('logout/', views.logout_view, name='logout'),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('dashboard/inventory/', dashboard_inventory_redirect, name='dashboard_inventory'),
    path('profile/', views.profile_view, name='profile'),

    # Legacy admin/system routes -> manager module
    path('users/', MM('mm_user_management'), name='user_management'),
    path('users/create/', MM('mm_create_user'), name='create_user'),
    path('users/<int:user_id>/edit/', MM('mm_edit_user'), name='edit_user'),
    path('users/<int:user_id>/delete/', MM('mm_delete_user'), name='delete_user'),
    path('users/<int:user_id>/', MM('mm_view_user_profile'), name='view_user_profile'),
    path('users/<int:user_id>/dashboard/', MM('manager_module_home'), name='view_user_dashboard'),
    path('backup/', MM('mm_database_backup'), name='database_backup'),
    path('backup/restore/', MM('mm_database_restore'), name='database_restore'),
    path('employees/', MM('mm_user_management'), name='admin_employee_list'),
    path('employees/add/', MM('mm_user_management'), name='admin_employee_add'),
    path('employees/<int:pk>/edit/', MM('mm_user_management'), name='admin_employee_edit'),
    path('employees/<int:pk>/deactivate/', MM('mm_user_management'), name='admin_employee_deactivate'),
    path('employees/archives/', MM('mm_user_management'), name='admin_employee_archives'),
    path('employees/<int:pk>/archive/', MM('mm_user_management'), name='admin_employee_archive'),
    path('employees/<int:pk>/restore/', MM('mm_user_management'), name='admin_employee_restore'),
    path('roles/', MM('mm_user_management'), name='role_list'),
    path('roles/add/', MM('mm_user_management'), name='role_add'),
    path('roles/<int:pk>/edit/', MM('mm_user_management'), name='role_edit'),
    path('roles/<int:pk>/delete/', MM('mm_user_management'), name='role_delete'),
    path('roles/routing-check/', MM('manager_module_home'), name='role_routing_check'),
    path('audit-logs/', MM('mm_audit_logs'), name='audit_logs'),
    path('audit-logs/export/', MM('mm_export_audit_logs'), name='export_audit_logs'),
    path('system-settings/', MM('mm_system_settings'), name='system_settings'),
    path('network-config/', MM('mm_network_config'), name='network_config'),
    path('system-metrics/', MM('manager_module_home'), name='system_metrics'),

    # Legacy manager routes -> manager module
    path('manager/', MM('manager_module_home'), name='manager_index'),
    path('credits/', views.credit_approvals, name='credit_approvals'),
    path('credits/<int:credit_id>/approve/', views.approve_credit, name='approve_credit'),
    path('kpis/', MM('manager_module_home'), name='kpis_dashboard'),
    path('kpis/config/', MM('manager_module_home'), name='kpi_config'),
    path('sales-targets/', MM('manager_module_home'), name='sales_targets'),
    path('promotions/', MM('manager_module_home'), name='promotions'),
    path('staff-schedule/', MM('manager_module_home'), name='staff_schedule'),
    path('pricing/', MM('manager_module_home'), name='pricing_management'),
    path('suppliers/', MM('mm_suppliers'), name='supplier_management'),
    path('suppliers/<int:supplier_id>/archive/', MM('mm_supplier_archive'), name='supplier_archive'),
    path('suppliers/<int:supplier_id>/restore/', MM('mm_supplier_restore'), name='supplier_restore'),
    path('suppliers/<int:supplier_id>/delete/', MM('mm_supplier_delete'), name='supplier_delete'),
    path('suppliers/list/', MM('mm_suppliers'), name='supplier_list_stock'),
    path('cash-monitoring/', MM('mm_cash_monitoring'), name='cash_monitoring'),
    path('cash-monitoring/drawer/<int:drawer_id>/', MM('mm_cash_monitoring_drawer_detail'), name='cash_monitoring_drawer_detail'),
    path('manager/expired-goods/', MM('mm_expiry_management'), name='manager_expired_goods'),
    path('manager/profit-loss/', MM('mm_pl_statement'), name='manager_profit_loss'),
    path('manager/sales-records/', MM('mm_sales_report'), name='manager_sales_records'),
    path('manager/inventory-summary/', MM('mm_inventory_management'), name='manager_inventory_summary'),
    path('manager/create-purchase-order/', MM('mm_create_purchase_order'), name='manager_create_purchase_order'),
    path('manager/low-stock/', MM('mm_restock'), name='manager_low_stock'),
    path('manager/purchase-orders/', MM('mm_purchase_order_list'), name='manager_purchase_order_list'),
    path('manager/purchase-orders/<int:po_id>/', MM('mm_view_purchase_order'), name='manager_view_purchase_order'),
    path('manager/purchase-orders/<int:po_id>/edit/', MM('mm_edit_purchase_order'), name='manager_edit_purchase_order'),
    path('manager/direct-received/', MM('mm_direct_received_list'), name='manager_direct_received_list'),
    path('manager/direct-received/<str:reference_id>/approve/', MM('mm_direct_received_approve'), name='manager_direct_received_approve'),
    path('manager/direct-received/<str:reference_id>/reject/', MM('mm_direct_received_reject'), name='manager_direct_received_reject'),
    path('manager/sales-analysis/', MM('mm_sales_report'), name='manager_sales_analysis'),
    path('manager/products/', MM('mm_product_list'), name='manager_product_list'),
    path('manager/products/create/', MM('mm_product_create'), name='manager_product_create'),
    path('manager/products/<int:product_id>/edit/', MM('mm_product_edit'), name='manager_product_edit'),

    # Stock Keeper views
    path('stock/<int:product_id>/update/', views.update_stock, name='update_stock'),

    # Accountant views
    path('expenses/create/', views.record_expense, name='record_expense'),

    # API endpoints for real-time updates
    path('api/dashboard-metrics/', views.dashboard_metrics, name='api_dashboard_metrics'),
    path('api/sales-chart/', views.sales_chart_data, name='api_sales_chart'),
    path('api/expense-chart/', views.expense_chart_data, name='api_expense_chart'),
    path('api/recent-transactions/', views.recent_transactions, name='api_recent_transactions'),
]
