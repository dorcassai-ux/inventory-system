"""
For testing: ensure every product that has stock has at least one location with stock.
Creates an adjustment movement to the first active location for products where
total stock > 0 but no location currently has any stock (e.g. legacy data without location).

WARNING: This creates new movements, so total stock will INCREASE (double) for any
product whose existing stock was not already at a location. Use only for testing.

Run: python manage.py backfill_stock_locations --confirm
     python manage.py backfill_stock_locations --dry-run  (no changes)
"""
from decimal import Decimal
from django.core.management.base import BaseCommand
from inventory.models import Product, Location
from inventory.utils_movements import create_adjustment_movement


class Command(BaseCommand):
    help = 'For testing: add location allocation for products that have stock but no location has stock.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only report what would be done')
        parser.add_argument('--confirm', action='store_true', help='Actually create adjustment movements')

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        confirm = options['confirm']
        if not dry_run and not confirm:
            self.stdout.write(self.style.WARNING(
                'Use --dry-run to see what would be done, or --confirm to apply. '
                'WARNING: This may double stock for products with unallocated stock.'
            ))
            return
        default_location = Location.objects.filter(is_active=True).order_by('name').first()
        if not default_location:
            self.stdout.write(self.style.ERROR('No active location found. Create at least one location.'))
            return
        products = Product.objects.filter(is_active=True)
        created = 0
        for product in products:
            total_retail = product.get_current_stock(unit_type='retail')
            if total_retail is None or total_retail <= 0:
                continue
            stock_at_loc = product.get_current_stock(location=default_location, unit_type='retail')
            if stock_at_loc and stock_at_loc > 0:
                continue
            total_at_locations = Decimal('0')
            for loc in Location.objects.filter(is_active=True).exclude(id=default_location.id):
                q = product.get_current_stock(location=loc, unit_type='retail') or Decimal('0')
                total_at_locations += q
            if total_at_locations > 0:
                continue
            if dry_run:
                self.stdout.write(
                    f'Would add adjustment: {product.name} (id={product.id}) '
                    f'+{total_retail} piece at {default_location.name}'
                )
                created += 1
                continue
            try:
                create_adjustment_movement(
                    product=product,
                    quantity=total_retail,
                    unit_type='piece',
                    adjustment_type='addition',
                    location=default_location,
                    reference_type='BackfillLocation',
                    reference_id='backfill-stock-locations',
                    notes='Testing: allocate stock to location (backfill)',
                )
                created += 1
                self.stdout.write(f'Added: {product.name} +{total_retail} at {default_location.name}')
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'Failed {product.name}: {e}'))
        if dry_run:
            self.stdout.write(self.style.SUCCESS(f'Dry run: would create {created} adjustment(s).'))
        else:
            self.stdout.write(self.style.SUCCESS(f'Created {created} adjustment movement(s).'))
