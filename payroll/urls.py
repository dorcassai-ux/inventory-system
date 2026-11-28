from django.urls import path
from . import views

app_name = 'payroll'

urlpatterns = [
    path('', views.employee_list, name='employee_list'),
    path('employees/add/', views.employee_add, name='employee_add'),
    path('employees/<int:pk>/', views.employee_detail, name='employee_detail'),
    path('employees/<int:pk>/edit/', views.employee_edit, name='employee_edit'),
    path('employees/<int:pk>/deactivate/', views.employee_deactivate, name='employee_deactivate'),
    path('pay/', views.salary_payment_create, name='payment_create'),
    path('pay/employee/<int:employee_id>/', views.salary_payment_create, name='payment_create_for_employee'),
    path('payments/', views.payment_list, name='payment_list'),
    path('payments/<int:pk>/', views.payment_detail, name='payment_detail'),
    path('payments/<int:pk>/edit/', views.payment_edit, name='payment_edit'),
    path('payments/<int:pk>/approve-pay/', views.payment_approve_and_pay, name='payment_approve_pay'),
    path('summary/', views.payroll_summary, name='payroll_summary'),
]
