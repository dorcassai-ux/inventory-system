from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0008_vatreturn_snapshots_adjustments'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TaxDeletionLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('deleted_at', models.DateTimeField(auto_now_add=True)),
                ('reason', models.CharField(blank=True, max_length=255)),
                ('tax_name_snapshot', models.CharField(max_length=100)),
                ('tax_rate_snapshot', models.DecimalField(decimal_places=6, max_digits=10)),
                ('tax_category_snapshot', models.CharField(max_length=16)),
                ('business_name_snapshot', models.CharField(max_length=200)),
                ('deleted_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='tax_deletions', to=settings.AUTH_USER_MODEL)),
                ('tax', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='deletion_logs', to='accounting.tax')),
            ],
            options={
                'verbose_name': 'Tax deletion log',
                'verbose_name_plural': 'Tax deletion logs',
                'ordering': ['-deleted_at'],
            },
        ),
    ]
