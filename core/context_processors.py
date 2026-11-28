def user_profile(request):
    """Add user profile to all templates"""
    if request.user.is_authenticated:
        return {
            'user_profile': request.user.userprofile,
            'is_admin': request.user.userprofile.role == 'admin',
            'is_manager': request.user.userprofile.role == 'manager',
            'is_accountant': request.user.userprofile.role == 'accountant',
            'is_sales': request.user.userprofile.role == 'sales',
            'is_stock_keeper': request.user.userprofile.role == 'stock_keeper',
        }
    return {}