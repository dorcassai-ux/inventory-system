# Generated manually for Role model and UserProfile.role max_length

from django.db import migrations, models


def seed_default_roles(apps, schema_editor):
    Role = apps.get_model('core', 'Role')
    defaults = [
        ('Administrator', 'admin', 'Full system access'),
        ('Store Manager', 'manager', 'Manager dashboard and approvals'),
        ('Accountant', 'accountant', 'Accounting and payroll'),
        ('Sales Person', 'sales', 'POS and sales'),
        ('Stock Keeper', 'stock_keeper', 'Inventory updates'),
    ]
    for name, code, desc in defaults:
        Role.objects.get_or_create(code=code, defaults={'name': name, 'description': desc})


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0002_kpidefinition_activesession_backuphistory_and_more'),
    ]

    operations = [
        migrations.CreateModel(
            name='Role',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=80)),
                ('code', models.CharField(help_text='Internal code e.g. admin, accountant', max_length=30, unique=True)),
                ('description', models.CharField(blank=True, max_length=255)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AlterField(
            model_name='userprofile',
            name='role',
            field=models.CharField(choices=[('admin', 'Administrator'), ('manager', 'Store Manager'), ('accountant', 'Accountant'), ('sales', 'Sales Person'), ('stock_keeper', 'Stock Keeper')], default='sales', max_length=30),
        ),
        migrations.RunPython(seed_default_roles, migrations.RunPython.noop),
    ]
