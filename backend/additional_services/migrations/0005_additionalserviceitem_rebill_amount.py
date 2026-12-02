from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MinValueValidator
from django.db import migrations, models


def convert_to_line_amounts(apps, schema_editor):
    item_model = apps.get_model("additional_services", "AdditionalServiceItem")
    items = item_model.objects.using(schema_editor.connection.alias)
    cent = Decimal("0.01")
    zero = Decimal("0.00")
    batch_size = 1000

    items.filter(is_rebillable=False).exclude(rebill_amount=zero).update(
        rebill_amount=zero
    )

    # The renamed column still contains the old unit price at this point.
    rebillable_items = (
        items.filter(is_rebillable=True).only("quantity", "rebill_amount").order_by("pk")
    )
    batch = list(rebillable_items[:batch_size])
    while batch:
        for item in batch:
            item.rebill_amount = (item.quantity * item.rebill_amount).quantize(
                cent, rounding=ROUND_HALF_UP
            )
        items.bulk_update(batch, ["rebill_amount"], batch_size=batch_size)
        batch = list(rebillable_items.filter(pk__gt=batch[-1].pk)[:batch_size])


class Migration(migrations.Migration):
    dependencies = [("additional_services", "0004_transportservice_and_more")]

    operations = [
        migrations.RemoveConstraint(
            model_name="additionalserviceitem",
            name="additional_item_nonnegative_price",
        ),
        migrations.RenameField(
            model_name="additionalserviceitem",
            old_name="price_per_unit",
            new_name="rebill_amount",
        ),
        migrations.AlterField(
            model_name="additionalserviceitem",
            name="rebill_amount",
            field=models.DecimalField(
                decimal_places=2,
                default=Decimal("0.00"),
                help_text=(
                    "Неотрицательная сумма за всю позицию. "
                    "Обязательна для перевыставляемой позиции, иначе равна нулю."
                ),
                max_digits=19,
                validators=[MinValueValidator(Decimal("0.00"))],
                verbose_name="К перевыставлению, ₽",
            ),
        ),
        migrations.AddConstraint(
            model_name="additionalserviceitem",
            constraint=models.CheckConstraint(
                condition=models.Q(rebill_amount__gte=0),
                name="additional_item_nonnegative_rebill",
            ),
        ),
        # Rounded totals and cleared amounts cannot recover the old unit prices.
        migrations.RunPython(convert_to_line_amounts),
    ]
