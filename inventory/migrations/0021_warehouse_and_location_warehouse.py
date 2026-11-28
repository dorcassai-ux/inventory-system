# Warehouse model + Location.warehouse FK

from django.db import migrations, models
import django.db.models.deletion


def warehouse_code_from_name(apps, schema_editor):
    from django.utils.text import slugify
    Warehouse = apps.get_model('inventory', 'Warehouse')
    for w in Warehouse.objects.all():
        if not w.code or not w.code.strip():
            base = (slugify(w.name) or 'wh')[:30].replace('-', '')
            w.code = f"WH-{base}" if base else "WH-1"
            w.save(update_fields=['code'])


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0020_set_all_products_active_for_testing'),
    ]

    operations = [
        migrations.CreateModel(
            name='Warehouse',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('code', models.CharField(blank=True, help_text='Auto-generated from name', max_length=50, unique=True)),
                ('name', models.CharField(help_text='Warehouse name', max_length=200)),
                ('description', models.TextField(blank=True)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AddField(
            model_name='location',
            name='warehouse',
            field=models.ForeignKey(
                blank=True,
                help_text='Parent warehouse for this shelf/storage location',
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='locations',
                to='inventory.warehouse'
            ),
        ),
        migrations.AlterField(
            model_name='location',
            name='location_type',
            field=models.CharField(
                choices=[
                    ('shelf', 'Shelf'),
                    ('refrigerator', 'Refrigerator'),
                    ('shop_floor', 'Shop Floor/Shelves'),
                    ('cold_storage', 'Cold Storage'),
                    ('frozen', 'Frozen Storage'),
                    ('dry_storage', 'Dry Storage'),
                    ('other', 'Other'),
                    ('warehouse', 'Warehouse (legacy)'),
                ],
                default='shelf',
                max_length=20
            ),
        ),
    ]
