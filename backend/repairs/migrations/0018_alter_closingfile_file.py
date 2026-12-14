import django.core.validators
from django.db import migrations, models

import repairs.models.repair_request


class Migration(migrations.Migration):
    dependencies = [
        ("repairs", "0017_repair_specification_rebill_and_replacement"),
    ]

    operations = [
        migrations.AlterField(
            model_name="closingfile",
            name="file",
            field=models.FileField(
                blank=True,
                help_text="Файл при закрытии заявки",
                upload_to=repairs.models.repair_request.closing_file_upload_to,
                validators=[
                    django.core.validators.FileExtensionValidator(
                        allowed_extensions=("pdf", "jpg", "jpeg")
                    ),
                ],
                verbose_name="Файл",
            ),
        ),
    ]
