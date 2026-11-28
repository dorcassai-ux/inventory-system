"""
Batch/Lot tracking: FEFO allocation, deduct by batch, returns restore batch.
"""
from decimal import Decimal
from django.db import transaction
from inventory.models import Product, StockBatch, StockMovement, Category


class BatchAllocationService:
    @classmethod
    def category_requires_batch(cls, product):
        return (
            getattr(product, 'category', None)
            and product.category.batch_tracking_enabled
        )

    @classmethod
    def get_available_batches_fefo(cls, product, quantity_base):
        """
        Return list of (batch, quantity_to_take) to satisfy quantity_base in base unit, FEFO.
        quantity_base: in product base unit.
        """
        if not cls.category_requires_batch(product):
            return []
        batches = (
            StockBatch.objects.filter(
                product=product,
                is_available=True,
                quantity__gt=0
            ).order_by('expiry_date', 'received_date')
        )
        remaining = Decimal(quantity_base)
        result = []
        for batch in batches:
            if remaining <= 0:
                break
            take = min(remaining, batch.quantity)
            if take > 0:
                result.append((batch, take))
                remaining -= take
        return result

    @classmethod
    def allocate_and_deduct(cls, product, quantity_base, reference_type, reference_id, user, movement_type='sale_retail_piece'):
        """
        Allocate batches (FEFO) and create outgoing movements. Call inside transaction.
        quantity_base: in base unit.
        """
        if not cls.category_requires_batch(product):
            return None
        allocations = cls.get_available_batches_fefo(product, quantity_base)
        total_allocated = sum(take for _, take in allocations)
        if total_allocated < quantity_base:
            raise ValueError(
                f'Insufficient batch stock for {product.name}: need {quantity_base} base, have {total_allocated}'
            )
        from inventory.ids import generate_movement_id
        for batch, take in allocations:
            mid = generate_movement_id()
            StockMovement.objects.create(
                movement_id=mid,
                product=product,
                batch=batch,
                movement_type=movement_type,
                unit_type='piece',
                quantity=-take,
                from_location=None,
                to_location=None,
                cost_per_unit=batch.purchase_price,
                total_cost=-(take * batch.purchase_price),
                reference_type=reference_type,
                reference_id=reference_id,
                created_by=user,
            )
            batch.quantity -= take
            batch.save(update_fields=['quantity'])
        return allocations

    @classmethod
    def return_to_batch(cls, product, batch, quantity_base, reference_type, reference_id, user):
        """Restore quantity to batch (e.g. return). Call inside transaction."""
        from inventory.ids import generate_movement_id
        mid = generate_movement_id()
        StockMovement.objects.create(
            movement_id=mid,
            product=product,
            batch=batch,
            movement_type='return',
            unit_type='piece',
            quantity=quantity_base,
            from_location=None,
            to_location=None,
            cost_per_unit=batch.purchase_price,
            total_cost=quantity_base * batch.purchase_price,
            reference_type=reference_type,
            reference_id=reference_id,
            created_by=user,
        )
        batch.quantity += quantity_base
        batch.save(update_fields=['quantity'])
