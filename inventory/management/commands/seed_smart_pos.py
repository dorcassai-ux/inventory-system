"""
Seed default Units and Price Lists for Smart Retail & Wholesale.
Run: python manage.py seed_smart_pos
"""
from django.core.management.base import BaseCommand
from inventory.models import Unit, PriceList


class Command(BaseCommand):
    help = 'Create default Units and Price Lists for Smart POS'

    def handle(self, *args, **options):
        units = [
            'piece', 'packet', 'pack', 'bottle', 'can', 'g', 'kg', 'ml', 'liter',
            'box_small', 'sachet', 'box', 'carton', 'case', 'crate', 'sack', 'pallet', 'drum', 'bag',
        ]
        for name in units:
            Unit.objects.get_or_create(name=name)
        self.stdout.write(self.style.SUCCESS(f'Units: {len(units)} ensured'))

        for name in ['Retail', 'Wholesale']:
            PriceList.objects.get_or_create(name=name)
        self.stdout.write(self.style.SUCCESS('Price Lists: Retail, Wholesale ensured'))
