from django.db import migrations, models
from django.db.models import Count


def reject_duplicate_pending(apps, schema_editor):
    Order = apps.get_model('orders', 'Order')
    duplicates = (Order.objects.using(schema_editor.connection.alias)
                  .filter(status='pending').values('user_id')
                  .annotate(total=Count('pk')).filter(total__gt=1))
    if duplicates.exists():
        raise RuntimeError('Duplicate pending orders exist. Review them manually; no orders were changed.')


class Migration(migrations.Migration):
    dependencies = [('orders', '0006_order_tracking_code')]
    operations = [
        migrations.RunPython(reject_duplicate_pending, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='order', name='unique_pending_order_per_user'),
        migrations.AddField(
            model_name='order', name='pending_user_key',
            field=models.GeneratedField(
                expression=models.Case(models.When(status='pending', then=models.F('user_id')),
                                       default=models.Value(None), output_field=models.BigIntegerField()),
                output_field=models.BigIntegerField(), db_persist=True, null=True),
        ),
        migrations.AddConstraint(model_name='order', constraint=models.UniqueConstraint(
            fields=('pending_user_key',), name='unique_pending_order_per_user')),
    ]
