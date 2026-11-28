from django.db import migrations

DEFAULT_CATEGORIES = [
    ('Rent', 'Shop rent and lease'),
    ('Utilities', 'Electricity, water, internet'),
    ('Stock purchases', 'Inventory bought outside direct receive'),
    ('Salaries', 'Staff wages and payroll'),
    ('Transport', 'Delivery and transport costs'),
    ('Other', 'Miscellaneous expenses'),
]


def seed_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model('accounting', 'ExpenseCategory')
    for name, description in DEFAULT_CATEGORIES:
        ExpenseCategory.objects.get_or_create(
            name=name,
            defaults={'description': description, 'is_active': True},
        )


def unseed_categories(apps, schema_editor):
    ExpenseCategory = apps.get_model('accounting', 'ExpenseCategory')
    names = [n for n, _ in DEFAULT_CATEGORIES]
    ExpenseCategory.objects.filter(name__in=names).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0011_alter_supplierpayment_payment_method'),
    ]

    operations = [
        migrations.RunPython(seed_categories, unseed_categories),
    ]
