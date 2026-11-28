from django.shortcuts import render, get_object_or_404
from django.contrib import messages
from django.shortcuts import redirect
from .permissions import sales_or_manager_required, user_can_view_sale
from django.http import HttpResponse
from django.template.loader import render_to_string
from .models import Sale, SaleItem, Receipt
from django.conf import settings
from decimal import Decimal
import os

def _receipt_amount_paid_and_balance(sale):
    """Get amount_paid and balance for a sale (from Receipt or total)."""
    total = sale.total_amount or Decimal('0')
    receipt = Receipt.objects.filter(sale=sale).order_by('issued_at').first()
    amount_paid = (receipt.amount_paid if receipt else total) if receipt else total
    balance = max(Decimal('0'), total - amount_paid)
    return amount_paid, balance

@sales_or_manager_required
def generate_receipt(request, sale_id):
    """Generate receipt for a sale"""
    sale = get_object_or_404(Sale, id=sale_id)
    if not user_can_view_sale(request.user, sale):
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('dashboard')
    
    # Get sale items
    sale_items = sale.items.all().select_related('product')
    
    # Calculate totals
    subtotal = sale.subtotal
    discount = sale.discount_amount
    vat = sale.vat_amount
    total = sale.total_amount
    amount_paid, balance = _receipt_amount_paid_and_balance(sale)
    
    context = {
        'sale': sale,
        'sale_items': sale_items,
        'subtotal': subtotal,
        'discount': discount,
        'vat': vat,
        'total': total,
        'amount_paid': amount_paid,
        'balance': balance,
        'store_name': get_store_setting('store_name', ''),
        'store_address': get_store_setting('store_address', ''),
        'store_phone': get_store_setting('store_phone', ''),
        'store_email': get_store_setting('store_email', ''),
    }
    
    return render(request, 'sales/receipt.html', context)

@sales_or_manager_required
def print_receipt(request, sale_id):
    """Print receipt (same as generate but with print styling)"""
    sale = get_object_or_404(Sale, id=sale_id)
    if not user_can_view_sale(request.user, sale):
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('dashboard')
    
    sale_items = sale.items.all().select_related('product')
    amount_paid, balance = _receipt_amount_paid_and_balance(sale)
    
    context = {
        'sale': sale,
        'sale_items': sale_items,
        'subtotal': sale.subtotal,
        'discount': sale.discount_amount,
        'vat': sale.vat_amount,
        'total': sale.total_amount,
        'amount_paid': amount_paid,
        'balance': balance,
        'store_name': get_store_setting('store_name', ''),
        'store_address': get_store_setting('store_address', ''),
        'store_phone': get_store_setting('store_phone', ''),
        'store_email': get_store_setting('store_email', ''),
        'print_mode': True,
    }
    
    return render(request, 'sales/receipt_print.html', context)

@sales_or_manager_required
def receipt_pdf(request, sale_id):
    """Generate PDF receipt (requires weasyprint or reportlab)"""
    sale = get_object_or_404(Sale, id=sale_id)
    if not user_can_view_sale(request.user, sale):
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('dashboard')
    try:
        from weasyprint import HTML
        from django.template.loader import render_to_string
        from django.http import HttpResponse
        import io
        sale_items = sale.items.all().select_related('product')
        amount_paid, balance = _receipt_amount_paid_and_balance(sale)
        
        context = {
            'sale': sale,
            'sale_items': sale_items,
            'subtotal': sale.subtotal,
            'discount': sale.discount_amount,
            'vat': sale.vat_amount,
            'total': sale.total_amount,
            'amount_paid': amount_paid,
            'balance': balance,
            'store_name': get_store_setting('store_name', ''),
            'store_address': get_store_setting('store_address', ''),
            'store_phone': get_store_setting('store_phone', ''),
            'store_email': get_store_setting('store_email', ''),
        }
        
        html_string = render_to_string('sales/receipt_pdf.html', context)
        html = HTML(string=html_string)
        pdf_file = html.write_pdf()
        
        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="receipt_{sale.invoice_number}.pdf"'
        return response
        
    except ImportError:
        from django.contrib import messages
        from django.shortcuts import redirect
        messages.error(request, 'PDF generation requires weasyprint. Install with: pip install weasyprint')
        return redirect('view_invoice', invoice_id=sale_id)

def get_store_setting(key, default=''):
    """Get store setting from SystemSetting model"""
    try:
        from core.models import SystemSetting
        setting = SystemSetting.objects.filter(key=key).first()
        return setting.value if setting else default
    except:
        return default
