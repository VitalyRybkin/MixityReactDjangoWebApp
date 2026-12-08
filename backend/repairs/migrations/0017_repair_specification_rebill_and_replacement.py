from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("repairs", "0016_allow_logistics_agreements"),
    ]

    operations = [
        migrations.AddField(
            model_name="repairspecification",
            name="rebill_amount",
            field=models.DecimalField(
                max_digits=19,
                decimal_places=2,
                default=Decimal("0.00"),
                validators=[MinValueValidator(Decimal("0.00"))],
                verbose_name="К перевыставлению, ₽",
                help_text=(
                    "Неотрицательная сумма за всю позицию. "
                    "Обязательна для перевыставляемой позиции, иначе равна нулю."
                ),
            ),
        ),
        migrations.AddConstraint(
            model_name="repairspecification",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    rebill_amount__gte=0,
                    rebill_amount__lte=Decimal("99999999999999999.99"),
                ),
                name="repair_specification_nonnegative_rebill",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="repairrequest",
            name="repair_request_logistics_at_site",
        ),
        migrations.AlterField(
            model_name="repairrequest",
            name="logistics_type",
            field=models.CharField(
                max_length=16,
                choices=[
                    ("delivery", "Доставка"),
                    ("pickup", "Вывоз"),
                    ("replacement", "Замена"),
                ],
                blank=True,
                null=True,
                default=None,
                verbose_name="Логистическая операция",
            ),
        ),
        migrations.AddConstraint(
            model_name="repairrequest",
            constraint=models.CheckConstraint(
                condition=(
                    models.Q(logistics_type__isnull=True)
                    | models.Q(
                        location="site",
                        logistics_type__in=("delivery", "pickup", "replacement"),
                    )
                ),
                name="repair_request_logistics_at_site",
            ),
        ),
    ]
