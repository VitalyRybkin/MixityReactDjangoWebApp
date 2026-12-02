from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("additional_services", "0005_additionalserviceitem_rebill_amount"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="additionalservicerequest",
            options={
                "ordering": ["-service_date", "-id"],
                "permissions": [
                    ("export_additionalservicerequest", "Can export additional services"),
                ],
                "verbose_name": "Заявка на дополнительную услугу",
                "verbose_name_plural": "Заявки на дополнительные услуги",
            },
        ),
    ]
