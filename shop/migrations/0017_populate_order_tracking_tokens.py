import uuid
from django.db import migrations

def populate_tracking_tokens(apps, schema_editor):
    Order = apps.get_model("shop", "Order")

    for order in Order.objects.filter(tracking_token__isnull=True).iterator():
        order.tracking_token = uuid.uuid4()
        order.save(update_fields=["tracking_token"])


class Migration(migrations.Migration):
    dependencies = [
        ("shop", "0016_order_tracking_token"),
    ]

    operations = [
        migrations.RunPython(
            populate_tracking_tokens,
            migrations.RunPython.noop
        ),
    ]
