from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("repairs", "0015_repair_request_logistics"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="repairrequest",
            name="repair_request_logistics_no_agreement",
        ),
    ]
