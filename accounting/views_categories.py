from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q
from .models import ExpenseCategory
from .forms import ExpenseCategoryForm

@login_required
def expense_categories(request):
    """Manage Expense Categories"""
    profile = request.user.userprofile
    if not profile.is_accountant and not profile.is_manager and not profile.is_admin:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    categories = ExpenseCategory.objects.all().order_by('name')
    search = request.GET.get('search', '').strip()
    if search:
        categories = categories.filter(
            Q(name__icontains=search) | Q(description__icontains=search)
        )
    
    if request.method == 'POST':
        category_id = request.POST.get('category_id')
        if category_id:
            category = get_object_or_404(ExpenseCategory, id=category_id)
            form = ExpenseCategoryForm(request.POST, instance=category)
        else:
            form = ExpenseCategoryForm(request.POST)
        
        if form.is_valid():
            form.save()
            messages.success(request, 'Expense category saved successfully!')
            return redirect('expense_categories')
    else:
        form = ExpenseCategoryForm()
    
    context = {
        'categories': categories,
        'form': form,
        'profile': profile,
        'search': search,
    }
    return render(request, 'accounting/expense_categories.html', context)

@login_required
def create_expense_category(request):
    """Create a new expense category"""
    profile = request.user.userprofile
    if not profile.is_accountant:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    if request.method == 'POST':
        form = ExpenseCategoryForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Expense category created successfully.")
            return redirect('expense_categories')
    else:
        form = ExpenseCategoryForm()
    
    context = {
        'form': form,
        'profile': profile,
    }
    return render(request, 'accounting/create_expense_category.html', context)

@login_required
def edit_expense_category(request, category_id):
    """Edit an existing expense category"""
    profile = request.user.userprofile
    if not profile.is_accountant:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    category = get_object_or_404(ExpenseCategory, id=category_id)
    if request.method == 'POST':
        form = ExpenseCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            messages.success(request, "Expense category updated successfully.")
            return redirect('expense_categories')
    else:
        form = ExpenseCategoryForm(instance=category)
    
    context = {
        'form': form,
        'category': category,
        'profile': profile,
    }
    return render(request, 'accounting/edit_expense_category.html', context)

@login_required
def delete_expense_category(request, category_id):
    """Delete an expense category"""
    profile = request.user.userprofile
    if not profile.is_accountant:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    category = get_object_or_404(ExpenseCategory, id=category_id)
    if request.method == 'POST':
        category.delete()
        messages.success(request, "Expense category deleted successfully.")
        return redirect('expense_categories')
    
    context = {
        'category': category,
        'profile': profile,
    }
    return render(request, 'accounting/delete_expense_category.html', context)
