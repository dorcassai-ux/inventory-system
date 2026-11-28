"""
Stock manager view: returned goods, damaged, wrong transactions, etc.
"""
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages

@login_required
def returns_and_damage_list(request):
    """List all returns (and items): damaged, wrong, defective, etc. for stock manager."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    from sales.models import ReturnTransaction, ReturnTransactionItem

    # All return transactions, newest first
    returns = ReturnTransaction.objects.all().select_related(
        'sale', 'customer', 'processed_by'
    ).prefetch_related('items', 'items__product').order_by('-created_at')

    # Filters
    status_filter = request.GET.get('status')
    condition_filter = request.GET.get('condition')
    disposition_filter = request.GET.get('disposition')
    if status_filter:
        returns = returns.filter(status=status_filter)
    if condition_filter:
        returns = returns.filter(items__condition=condition_filter).distinct()
    if disposition_filter:
        returns = returns.filter(items__disposition=disposition_filter).distinct()

    # Limit for performance
    returns = returns[:200]

    context = {
        'returns': returns,
        'profile': profile,
        'status_filter': status_filter,
        'condition_filter': condition_filter,
        'disposition_filter': disposition_filter,
    }
    return render(request, 'inventory/returns_and_damage_list.html', context)
