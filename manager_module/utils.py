"""Helpers for unified store back office at /manager-module/."""


def is_manager_module_request(request):
    return (request.path or '').startswith('/manager-module/')


def manager_products_list_url(request):
    return 'mm_product_list'


def manager_suppliers_url(request):
    return 'mm_suppliers'


def manager_expense_list_url(request):
    return 'mm_expense_list'
