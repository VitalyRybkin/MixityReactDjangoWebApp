"""Switch price ownership only on an empty table.

Reversible while empty. Once object prices exist, restore a pre-migration
backup or plan an explicit data conversion before rollback. Multiple objects
can have different prices for the same customer, product and date.
"""

import django.db.models.deletion
from django.db import migrations, models


def require_empty_history(apps, schema_editor):
    history = apps.get_model("catalog", "SalesPriceHistory")
    connection = schema_editor.connection
    if connection.vendor == "postgresql":
        # Held through the DDL until the atomic migration commits.
        table = schema_editor.quote_name(history._meta.db_table)
        schema_editor.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
    if history.objects.using(connection.alias).exists():
        raise RuntimeError(
            "SalesPriceHistory must be empty before changing price ownership. "
            "Preserve the records and plan a separate data migration."
        )


class Migration(migrations.Migration):
    atomic = True
    dependencies = [
        ("catalog", "0025_alter_appunit_title"),
        ("order", "0018_client_bank_account_client_bank_bik_client_bank_name_and_more"),
    ]

    operations = [
        migrations.RunPython(require_empty_history, migrations.RunPython.noop),
        migrations.AlterUniqueTogether(name="salespricehistory", unique_together=set()),
        migrations.RemoveField(model_name="salespricehistory", name="customer"),
        migrations.AddField(
            model_name="salespricehistory",
            name="construction_object",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="sales_price_history",
                to="order.constructionobject",
            ),
        ),
        migrations.AddConstraint(
            model_name="salespricehistory",
            constraint=models.UniqueConstraint(
                fields=["product", "construction_object", "date"],
                name="uniq_sales_price_product_object_date",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, require_empty_history),
    ]
