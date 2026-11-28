# Generic break-bulk: allow transfer in base or bulk units

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0021_warehouse_and_location_warehouse'),
    ]

    operations = [
        migrations.AddField(
            model_name='breakbulktransfer',
            name='transfer_unit',
            field=models.CharField(
                choices=[('base', 'Base (e.g. pieces)'), ('bulk', 'Bulk (e.g. boxes)')],
                default='bulk',
                max_length=10,
                help_text='Unit for transfer quantity: base (pieces) or bulk (boxes).'
            ),
        ),
    ]
