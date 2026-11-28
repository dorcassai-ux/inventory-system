from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages

@login_required
def index(request):
    """Inventory management home page"""
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'mm_inventory_management')
    if resp:
        return resp
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    return render(request, 'inventory/index.html', {
        'title': 'Inventory Management',
        'profile': profile
    })
