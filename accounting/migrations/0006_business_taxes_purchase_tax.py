# Per-business taxes, validity dates, PurchaseTax; remove TaxConfiguration

import django.core.validators
import django.db.models.deletion
from decimal import Decimal
from django.db import migrations, models


def forwards_migrate_taxes(apps, schema_editor):
    Tax = apps.get_model('accounting', 'Tax')
    TaxConfiguration = apps.get_model('accounting', 'TaxConfiguration')
    Business = apps.get_model('sales', 'Business')

    for cfg in TaxConfiguration.objects.select_related('tax', 'business').iterator():
        if not cfg.is_enabled:
            continue
        t = cfg.tax
        Tax.objects.create(
            business_id=cfg.business_id,
            name=t.name,
            rate=t.rate,
            category='VAT_LIKE',
            active=bool(t.active),
            mandatory=bool(t.mandatory),
            effective_from=None,
            valid_to=None,
        )

    first_bus = Business.objects.order_by('pk').first()
    for t in Tax.objects.filter(business__isnull=True):
        if not first_bus:
            break
        base = (t.name or 'Tax')[:100]
        name = base
        suffix = 0
        while Tax.objects.filter(business_id=first_bus.pk, name=name).exists():
            suffix += 1
            name = f'{base} ({suffix})'[:100]
        Tax.objects.create(
            business_id=first_bus.pk,
            name=name,
            rate=t.rate,
            category='VAT_LIKE',
            active=bool(t.active),
            mandatory=bool(t.mandatory),
            effective_from=None,
            valid_to=None,
        )

    Tax.objects.filter(business__isnull=True).delete()
    TaxConfiguration.objects.all().delete()


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0005_accountant_pos_taxes'),
        ('sales', '0021_saletax_tax_category'),
        ('inventory', '0027_tax_engine_and_business'),
    ]
    atomic = False

    operations = [
        migrations.AlterField(
            model_name='tax',
            name='name',
            field=models.CharField(max_length=100),
        ),
        migrations.AddField(
            model_name='tax',
            name='business',
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='taxes',
                to='sales.business',
            ),
        ),
        migrations.AddField(
            model_name='tax',
            name='category',
            field=models.CharField(
                choices=[
                    ('VAT_LIKE', 'VAT-like (output/input VAT reporting)'),
                    ('NON_VAT', 'Government levy (not part of VAT)'),
                    ('CHARGE', 'Service or private charge'),
                ],
                db_index=True,
                default='VAT_LIKE',
                help_text='VAT_LIKE rolls into VAT returns; other categories are reported separately.',
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name='tax',
            name='effective_from',
            field=models.DateField(
                blank=True,
                help_text='First date this rate applies (inclusive). Empty = no start limit.',
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='tax',
            name='valid_to',
            field=models.DateField(
                blank=True,
                help_text='Last date this rate applies (inclusive). Empty = no end limit.',
                null=True,
            ),
        ),
        migrations.AlterField(
            model_name='tax',
            name='active',
            field=models.BooleanField(
                default=True,
                help_text='Inactive taxes are ignored at POS and on new purchases.',
            ),
        ),
        migrations.AlterField(
            model_name='tax',
            name='mandatory',
            field=models.BooleanField(
                default=False,
                help_text='Advisory flag for accountants.',
            ),
        ),
        migrations.RunPython(forwards_migrate_taxes, noop_reverse),
        migrations.AlterField(
            model_name='tax',
            name='business',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='taxes',
                to='sales.business',
            ),
        ),
        migrations.AddConstraint(
            model_name='tax',
            constraint=models.UniqueConstraint(
                fields=('business', 'name'),
                name='uniq_tax_business_name',
            ),
        ),
        migrations.AlterModelOptions(
            name='tax',
            options={'ordering': ['business', 'name'], 'verbose_name_plural': 'Taxes'},
        ),
        migrations.DeleteModel(
            name='TaxConfiguration',
        ),
        migrations.CreateModel(
            name='PurchaseTax',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tax_name', models.CharField(max_length=100)),
                ('tax_rate', models.DecimalField(decimal_places=6, max_digits=10)),
                ('tax_amount', models.DecimalField(decimal_places=2, max_digits=12)),
                (
                    'tax_category',
                    models.CharField(
                        choices=[
                            ('VAT_LIKE', 'VAT-like (output/input VAT reporting)'),
                            ('NON_VAT', 'Government levy (not part of VAT)'),
                            ('CHARGE', 'Service or private charge'),
                        ],
                        default='VAT_LIKE',
                        max_length=16,
                    ),
                ),
                (
                    'business',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name='purchase_taxes',
                        to='sales.business',
                    ),
                ),
                (
                    'movement',
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name='purchase_taxes',
                        to='inventory.stockmovement',
                    ),
                ),
            ],
            options={
                'ordering': ['movement', 'id'],
            },
        ),
    ]
