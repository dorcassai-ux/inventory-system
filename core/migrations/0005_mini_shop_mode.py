"""Mini shop: manager gets full permissions; hide accountant/stock_keeper roles."""
from django.db import migrations


def apply_mini_shop(apps, schema_editor):
    UserProfile = apps.get_model('core', 'UserProfile')
    Role = apps.get_model('core', 'Role')
    for profile in UserProfile.objects.filter(role='manager'):
        profile.can_manage_inventory = True
        profile.can_manage_users = True
        profile.can_approve_credit = True
        profile.can_view_reports = True
        profile.save(update_fields=[
            'can_manage_inventory', 'can_manage_users', 'can_approve_credit', 'can_view_reports',
        ])
    Role.objects.filter(code__in=('accountant', 'stock_keeper')).update(is_active=False)
    Role.objects.filter(code='manager').update(
        description='Shop owner: inventory, sales, finance, users, settings (manager module)',
    )
    Role.objects.filter(code='sales').update(
        description='Cashier: POS and own sales only',
    )


def reverse_mini_shop(apps, schema_editor):
    Role = apps.get_model('core', 'Role')
    Role.objects.filter(code__in=('accountant', 'stock_keeper')).update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0004_userprofile_force_password_change'),
    ]

    operations = [
        migrations.RunPython(apply_mini_shop, reverse_mini_shop),
    ]
