"""
Receipt and Invoice Generation Views
GRA-compliant document generation for Ghanaian grocery stores
"""
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from .permissions import (
    sales_or_manager_required,
    user_can_view_sale,
    user_can_view_return,
    user_can_view_customer_account,
)
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.db import transaction, models
from django.utils import timezone
from decimal import Decimal
from .models import (
    Sale, Receipt, Invoice, CreditNote, PaymentReceipt, CustomerStatement,
    ReturnTransaction, Customer, SaleTax
)
from .utils import format_cedi, log_sales_audit

@sales_or_manager_required
@transaction.atomic
def generate_sale_receipt(request, sale_id):
    """Automatically generate receipt for a sale"""
    sale = get_object_or_404(Sale, id=sale_id)
    if not user_can_view_sale(request.user, sale):
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('dashboard')
    
    # Get or create receipt
    receipt = Receipt.objects.filter(sale=sale, receipt_type='sale').first()
    
    if not receipt:
        # Get store info (from settings or default)
        from core.models import SystemSetting
        store_name = SystemSetting.objects.filter(key='store_name').first()
        store_name = store_name.value if store_name else ""
        
        store_address = SystemSetting.objects.filter(key='store_address').first()
        store_address = store_address.value if store_address else ""
        
        store_phone = SystemSetting.objects.filter(key='store_phone').first()
        store_phone = store_phone.value if store_phone else ""
        
        store_tin = SystemSetting.objects.filter(key='store_tin').first()
        store_tin = store_tin.value if store_tin else ""
        
        # Create receipt
        receipt = Receipt.objects.create(
            receipt_type='sale',
            sale=sale,
            customer=sale.customer,
            customer_name=sale.customer_name,
            subtotal=sale.subtotal,
            nhil_amount=sale.nhil_amount,
            getfund_amount=sale.getfund_amount,
            vat_amount=sale.vat_amount,
            total_tax=sale.total_tax,
            discount_amount=sale.discount_amount,
            total_amount=sale.total_amount,
            payment_method=sale.payment_method,
            amount_paid=sale.total_amount,
            change_amount=Decimal('0'),
            gra_reference=sale.gra_reference,
            is_fiscal=sale.is_fiscal,
            store_name=store_name,
            store_address=store_address,
            store_phone=store_phone,
            store_tin=store_tin,
            issued_by=request.user
        )
        
        # Log audit
        log_sales_audit(
            'sale_completed',
            request.user,
            sale=sale,
            description=f"Receipt {receipt.receipt_number} generated for sale {sale.invoice_number}",
            request=request
        )
    
    # Calculate balance due for credit sales
    balance_due = Decimal('0')
    if receipt.payment_method == 'credit' and receipt.amount_paid < receipt.total_amount:
        balance_due = receipt.total_amount - receipt.amount_paid
    
    sale_taxes = list(
        SaleTax.objects.filter(sale=sale).order_by('id').values('tax_name', 'tax_rate', 'tax_amount')
    )
    for t in sale_taxes:
        t['rate_percent'] = (Decimal(str(t.get('tax_rate') or 0)) * Decimal('100'))

    return render(request, 'sales/receipts/sale_receipt.html', {
        'receipt': receipt,
        'sale': sale,
        'sale_items': sale.items.all().select_related('product'),
        'balance_due': balance_due,
        'sale_taxes': sale_taxes,
    })

@sales_or_manager_required
def print_receipt(request, receipt_id):
    """Print receipt"""
    receipt = get_object_or_404(Receipt, id=receipt_id)
    if receipt.sale_id and not user_can_view_sale(request.user, receipt.sale):
        messages.error(request, 'You do not have permission to view this receipt.')
        return redirect('dashboard')
    
    # Mark as printed
    receipt.is_printed = True
    receipt.printed_at = timezone.now()
    receipt.save()
    
    sale = receipt.sale
    amount_paid = receipt.amount_paid if receipt.amount_paid is not None else (receipt.total_amount or Decimal('0'))
    receipt_balance = (receipt.total_amount or Decimal('0')) - amount_paid
    return render(request, 'sales/receipts/print_receipt.html', {
        'receipt': receipt,
        'sale': sale,
        'sale_items': sale.items.all().select_related('product') if sale else [],
        'receipt_balance': max(receipt_balance, Decimal('0')),
    })

@sales_or_manager_required
@transaction.atomic
def generate_invoice(request, sale_id):
    """Generate invoice for credit sales"""
    sale = get_object_or_404(Sale, id=sale_id)
    if not user_can_view_sale(request.user, sale):
        messages.error(request, 'You do not have permission to view this invoice.')
        return redirect('dashboard')
    
    # Check if invoice already exists
    invoice = Invoice.objects.filter(sale=sale).first()
    
    if not invoice and sale.payment_method == 'credit':
        # Get store info
        from core.models import SystemSetting
        store_name = SystemSetting.objects.filter(key='store_name').first()
        store_name = store_name.value if store_name else ""
        
        store_address = SystemSetting.objects.filter(key='store_address').first()
        store_address = store_address.value if store_address else ""
        
        # Get customer billing address
        billing_address = sale.customer.address if sale.customer else sale.customer_name
        
        # Calculate due date (30 days from sale)
        from datetime import timedelta
        due_date = sale.sale_date.date() + timedelta(days=30)
        
        # Create invoice
        invoice = Invoice.objects.create(
            invoice_number=sale.invoice_number,
            invoice_type='tax' if sale.customer else 'proforma',
            sale=sale,
            customer=sale.customer,
            billing_address=billing_address,
            shipping_address=billing_address,
            subtotal=sale.subtotal,
            nhil_amount=sale.nhil_amount,
            getfund_amount=sale.getfund_amount,
            vat_amount=sale.vat_amount,
            total_tax=sale.total_tax,
            discount_amount=sale.discount_amount,
            total_amount=sale.total_amount,
            payment_terms="Net 30 days",
            due_date=due_date,
            gra_reference=sale.gra_reference,
            is_fiscal=sale.is_fiscal,
            store_name=store_name,
            store_address=store_address,
            status='pending',
            issued_by=request.user
        )
        
        # Log audit
        log_sales_audit(
            'sale_completed',
            request.user,
            sale=sale,
            description=f"Invoice {invoice.invoice_number} generated",
            request=request
        )
    
    sale_taxes = list(
        SaleTax.objects.filter(sale=sale).order_by('id').values('tax_name', 'tax_rate', 'tax_amount')
    )
    for t in sale_taxes:
        t['rate_percent'] = (Decimal(str(t.get('tax_rate') or 0)) * Decimal('100'))

    return render(request, 'sales/invoices/tax_invoice.html', {
        'invoice': invoice,
        'sale': sale,
        'sale_items': sale.items.all().select_related('product'),
        'sale_taxes': sale_taxes,
    })

@sales_or_manager_required
@transaction.atomic
def generate_return_receipt(request, return_id):
    """Generate receipt for return transaction"""
    return_transaction = get_object_or_404(ReturnTransaction, id=return_id)
    if not user_can_view_return(request.user, return_transaction):
        messages.error(request, 'You do not have permission to view this return receipt.')
        return redirect('dashboard')
    
    # Check if receipt already exists
    receipt = Receipt.objects.filter(return_transaction=return_transaction, receipt_type='return').first()
    
    if not receipt:
        # Get store info
        from core.models import SystemSetting
        store_name = SystemSetting.objects.filter(key='store_name').first()
        store_name = store_name.value if store_name else ""
        
        # Create return receipt
        receipt = Receipt.objects.create(
            receipt_type='return',
            return_transaction=return_transaction,
            sale=return_transaction.sale,
            customer=return_transaction.customer,
            subtotal=return_transaction.subtotal,
            total_tax=return_transaction.tax_refund,
            total_amount=return_transaction.refund_amount,
            payment_method='cash',  # Returns typically cash
            amount_paid=return_transaction.refund_amount,
            store_name=store_name,
            issued_by=request.user
        )
    
    # Balance after return (e.g. customer credit balance; 0 if full refund)
    balance_after_return = getattr(return_transaction.customer, 'outstanding_balance', 0) if return_transaction.customer else Decimal('0')
    return render(request, 'sales/receipts/return_receipt.html', {
        'receipt': receipt,
        'return_transaction': return_transaction,
        'return_items': return_transaction.items.all().select_related('sale_item__product'),
        'balance_after_return': balance_after_return,
    })

@sales_or_manager_required
@transaction.atomic
def generate_credit_note(request, return_id):
    """Generate credit note for return"""
    return_transaction = get_object_or_404(ReturnTransaction, id=return_id)
    if not user_can_view_return(request.user, return_transaction):
        messages.error(request, 'You do not have permission to view this credit note.')
        return redirect('dashboard')
    
    # Check if credit note already exists
    credit_note = CreditNote.objects.filter(return_transaction=return_transaction).first()
    
    if not credit_note:
        # Get store info
        from core.models import SystemSetting
        store_name = SystemSetting.objects.filter(key='store_name').first()
        store_name = store_name.value if store_name else ""
        
        # Create credit note
        credit_note = CreditNote.objects.create(
            return_transaction=return_transaction,
            customer=return_transaction.customer,
            refund_amount=return_transaction.subtotal,
            tax_refund=return_transaction.tax_refund,
            total_refund=return_transaction.refund_amount,
            reason=return_transaction.reason,
            gra_reference=return_transaction.gra_reference,
            store_name=store_name,
            issued_by=request.user
        )
    
    return render(request, 'sales/invoices/credit_note.html', {
        'credit_note': credit_note,
        'return_transaction': return_transaction,
        'return_items': return_transaction.items.all().select_related('sale_item__product')
    })

@sales_or_manager_required
@transaction.atomic
def generate_payment_receipt(request, customer_id):
    """Generate payment receipt for credit payment"""
    if request.method == 'POST':
        customer = get_object_or_404(Customer, id=customer_id)
        if not user_can_view_customer_account(request.user, customer):
            messages.error(request, 'You do not have permission to record this payment.')
            return redirect('dashboard')
        
        amount_paid = Decimal(request.POST.get('amount_paid', 0))
        payment_method = request.POST.get('payment_method', 'cash')
        payment_reference = request.POST.get('payment_reference', '')
        invoice_id = request.POST.get('invoice_id', None)
        
        if amount_paid <= 0:
            messages.error(request, 'Invalid payment amount')
            return redirect('customers')
        
        # Get previous balance
        previous_balance = customer.outstanding_balance
        
        # Update customer balance
        customer.outstanding_balance -= amount_paid
        if customer.outstanding_balance < 0:
            customer.outstanding_balance = Decimal('0')
        customer.save()
        
        new_balance = customer.outstanding_balance
        
        # Get invoice if provided
        invoice = None
        if invoice_id:
            invoice = Invoice.objects.filter(id=invoice_id).first()
        
        # Get store info
        from core.models import SystemSetting
        store_name = SystemSetting.objects.filter(key='store_name').first()
        store_name = store_name.value if store_name else ""
        
        # Create payment receipt
        payment_receipt = PaymentReceipt.objects.create(
            customer=customer,
            invoice=invoice,
            amount_paid=amount_paid,
            payment_method=payment_method,
            payment_reference=payment_reference,
            previous_balance=previous_balance,
            new_balance=new_balance,
            store_name=store_name,
            issued_by=request.user
        )
        
        messages.success(request, f'Payment receipt {payment_receipt.receipt_number} generated')
        
        return render(request, 'sales/receipts/payment_receipt.html', {
            'payment_receipt': payment_receipt,
            'customer': customer
        })
    
    return redirect('customers')

@sales_or_manager_required
def generate_customer_statement(request, customer_id):
    """Generate customer account statement"""
    customer = get_object_or_404(Customer, id=customer_id)
    if not user_can_view_customer_account(request.user, customer):
        messages.error(request, 'You do not have permission to view this statement.')
        return redirect('dashboard')
    
    # Get date range
    from datetime import datetime, timedelta
    period_end = timezone.now().date()
    period_start = period_end - timedelta(days=30)  # Last 30 days
    
    # Get opening balance (balance at start of period)
    # This would need to be calculated from historical data
    opening_balance = customer.outstanding_balance
    
    # Get charges (credit sales) in period
    charges = Sale.objects.filter(
        customer=customer,
        payment_method='credit',
        sale_date__date__gte=period_start,
        sale_date__date__lte=period_end
    ).aggregate(total=models.Sum('total_amount'))
    total_charges = charges['total'] or Decimal('0')
    
    # Get payments in period
    payments = PaymentReceipt.objects.filter(
        customer=customer,
        issued_at__date__gte=period_start,
        issued_at__date__lte=period_end
    ).aggregate(total=models.Sum('amount_paid'))
    total_payments = payments['total'] or Decimal('0')
    
    # Calculate closing balance
    closing_balance = opening_balance + total_charges - total_payments
    
    # Get store info
    from core.models import SystemSetting
    store_name = SystemSetting.objects.filter(key='store_name').first()
    store_name = store_name.value if store_name else ""
    
    # Create statement
    statement = CustomerStatement.objects.create(
        customer=customer,
        period_start=period_start,
        period_end=period_end,
        opening_balance=opening_balance,
        closing_balance=closing_balance,
        total_charges=total_charges,
        total_payments=total_payments,
        store_name=store_name,
        generated_by=request.user
    )
    
    # Get transactions for statement
    credit_sales = Sale.objects.filter(
        customer=customer,
        payment_method='credit',
        sale_date__date__gte=period_start,
        sale_date__date__lte=period_end
    ).order_by('sale_date')
    
    payment_receipts = PaymentReceipt.objects.filter(
        customer=customer,
        issued_at__date__gte=period_start,
        issued_at__date__lte=period_end
    ).order_by('issued_at')
    
    return render(request, 'sales/invoices/customer_statement.html', {
        'statement': statement,
        'customer': customer,
        'credit_sales': credit_sales,
        'payment_receipts': payment_receipts
    })
