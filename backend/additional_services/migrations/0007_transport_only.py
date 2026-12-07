import django.db.models.deletion
from django.db import migrations, models

from additional_services.quantities import validate_transport_quantity


def check_no_zero_quantities(apps, schema_editor):
    item = apps.get_model("additional_services", "AdditionalServiceItem")
    if item.objects.using(schema_editor.connection.alias).filter(quantity=0).exists():
        raise RuntimeError(
            "Cannot restore the former positive quantity constraint while zero-quantity "
            "additional service items exist."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("additional_services", "0006_alter_additionalservicerequest_options"),
    ]

    operations = [
        # Retain provider and catalog foreign keys on existing requests and items.
        migrations.AlterField(
            model_name="additionalservicerequest",
            name="repair_company",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="additional_service_requests",
                to="repairs.repaircompany",
                verbose_name="Ремонтирующая компания",
            ),
        ),
        migrations.AlterField(
            model_name="additionalserviceitem",
            name="service",
            field=models.ForeignKey(
                blank=True,
                editable=False,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="additional_service_items",
                to="repairs.repairservice",
                verbose_name="Услуга из справочника",
            ),
        ),
        migrations.AlterField(
            model_name="additionalserviceitem",
            name="category",
            field=models.CharField(
                choices=[
                    ("transport", "Транспорт / спецтехника"),
                    ("specialist", "Услуги специалиста"),
                ],
                default="transport",
                editable=False,
                max_length=12,
            ),
        ),
        migrations.AlterField(
            model_name="additionalserviceitem",
            name="quantity",
            field=models.DecimalField(
                decimal_places=3,
                max_digits=10,
                validators=[validate_transport_quantity],
            ),
        ),
        migrations.RemoveConstraint(
            model_name="additionalserviceitem",
            name="additional_item_positive_quantity",
        ),
        migrations.AddConstraint(
            model_name="additionalserviceitem",
            constraint=models.CheckConstraint(
                condition=models.Q(quantity__gte=0),
                name="additional_item_nonnegative_quantity",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, check_no_zero_quantities),
    ]
