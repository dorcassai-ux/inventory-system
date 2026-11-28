"""Apply pending direct stock receipts after manager approval."""

from django.db import transaction
from django.utils import timezone

from inventory.models import DirectReceiptApproval, PendingDirectReceipt
from inventory.utils_movements import create_purchase_movement


@transaction.atomic
def approve_and_apply_direct_receipt(
    reference_id,
    user,
    expiry_date=None,
    batch_number=None,
    serial_numbers_raw=None,
):
    """
    Approve a direct receipt reference and post stock movements for all pending lines.
    Returns the number of lines applied.
    """
    rows = list(
        PendingDirectReceipt.objects.filter(
            reference_id=reference_id,
            applied_at__isnull=True,
        ).select_related('product', 'to_location')
    )
    if not rows:
        raise ValueError('Receipt not found or already applied.')

    approval, _ = DirectReceiptApproval.objects.get_or_create(
        reference_id=reference_id,
        defaults={'status': 'pending'},
    )
    if approval.status == 'rejected':
        raise ValueError('Receipt was rejected and cannot be applied.')

    now = timezone.now()
    if approval.status != 'approved':
        approval.status = 'approved'
        approval.approved_by = user
        approval.approved_at = now
        approval.save(update_fields=['status', 'approved_by', 'approved_at'])

    count = 0
    for rec in rows:
        create_purchase_movement(
            product=rec.product,
            quantity=rec.quantity,
            unit_type='box',
            to_location=rec.to_location,
            reference_type='DirectReceiving',
            reference_id=reference_id,
            created_by=user,
            notes=rec.notes,
            cost_price=rec.cost_price,
            cost_includes_vat=rec.cost_includes_vat,
            expiry_date=expiry_date or rec.expiry_date,
            batch_number=batch_number or rec.batch_number or None,
        )
        rec.applied_at = now
        rec.save(update_fields=['applied_at'])
        count += 1
    return count


def apply_pending_direct_receipt(reference_id, user, **kwargs):
    """Alias used when applying already-approved pending lines."""
    return approve_and_apply_direct_receipt(reference_id, user, **kwargs)
