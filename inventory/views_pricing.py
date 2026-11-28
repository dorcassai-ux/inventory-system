"""
Pricing Setup Views - Manager workflow for setting prices on received products
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from decimal import Decimal

from .models import Product
from .forms import ProductForm
from core.models import AuditLog


@login_required
def pricing_setup_list(request):
    """List products that need pricing setup (status='received')"""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.is_manager or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page. Only Admin and Inventory Manager can set pricing.")
        return redirect('dashboard')
    
    # Get products that are received (or needs setup) but not yet priced
    products = Product.objects.filter(
        product_status__in=['received_setup', 'received'],
        is_active=True
    ).select_related('category', 'supplier').order_by('-created_at')
    
    context = {
        'products': products,
        'profile': profile,
    }
    return render(request, 'inventory/pricing/pricing_setup_list.html', context)


@login_required
@transaction.atomic
def pricing_setup(request, product_id):
    """Set pricing for a received product - Manager action"""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.is_manager or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to set pricing. Cashiers cannot modify pricing.")
        return redirect('dashboard')
    
    product = get_object_or_404(Product, id=product_id, is_active=True)
    
    if product.product_status not in ['received_setup', 'received', 'priced']:
        messages.warning(request, f"Product '{product.name}' is already priced and shelved.")
        return redirect('pricing_setup_list')
    
    if request.method == 'POST':
        # Get pricing data
        cost_price = Decimal(str(request.POST.get('cost_price', 0)))
        wholesale_price = Decimal(str(request.POST.get('wholesale_price', 0)))
        retail_price = Decimal(str(request.POST.get('retail_price', 0)))
        
        # Validation
        errors = []
        if cost_price <= 0:
            errors.append("Cost price must be greater than 0")
        if wholesale_price <= 0:
            errors.append("Wholesale price must be greater than 0")
        if retail_price <= 0:
            errors.append("Retail price must be greater than 0")
        
        if wholesale_price <= cost_price:
            errors.append("Wholesale price must be greater than cost price")
        
        # Calculate cost per piece for validation
        if product.conversion_factor > 0:
            cost_per_piece = cost_price / product.conversion_factor
            if retail_price <= cost_per_piece:
                errors.append(f"Retail price per piece (GH₵{retail_price}) must be greater than cost per piece (GH₵{cost_per_piece:.2f})")
        
        # Calculate retail price per box equivalent
        retail_price_per_box = retail_price * product.conversion_factor
        if retail_price_per_box <= wholesale_price:
            errors.append(f"Retail price per box (GH₵{retail_price_per_box:.2f}) should be greater than wholesale price (GH₵{wholesale_price})")
        
        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            product.cost_price = cost_price
            product.cost_price_set = True
            product.product_status = 'priced'
            product.save(update_fields=['cost_price', 'cost_price_set', 'product_status'])
            from inventory.services import PricingService
            PricingService.update_prices_from_cost(product)  # Apply markup from Price Lists
            PricingService.set_product_prices(product, retail_price, wholesale_price)  # Override with manual if used
            
            # Log audit
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                description=f'Pricing set for {product.name}: Cost=GH₵{cost_price}, Wholesale=GH₵{wholesale_price}, Retail=GH₵{retail_price}',
                related_object_type='Product',
                related_object_id=product.id
            )
            
            messages.success(request, f'Pricing set successfully for {product.name}! Product is now ready for shelving.')
            return redirect('pricing_setup_list')
    
    # Calculate cost per piece for display
    cost_per_piece = Decimal('0')
    if product.cost_price > 0 and product.conversion_factor > 0:
        cost_per_piece = product.cost_price / product.conversion_factor
    
    context = {
        'product': product,
        'cost_per_piece': cost_per_piece,
        'profile': profile,
    }
    return render(request, 'inventory/pricing/pricing_setup.html', context)
