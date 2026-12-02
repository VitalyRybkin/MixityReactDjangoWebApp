from django.db import migrations


def create_agreement_number_sequence(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return

    schema_editor.execute(
        "LOCK TABLE repairs_repairrequest IN SHARE ROW EXCLUSIVE MODE"
    )
    schema_editor.execute(
        "CREATE SEQUENCE repairs_agreement_number_seq AS integer START WITH 1 NO CYCLE"
    )
    schema_editor.execute(
        """
        SELECT setval(
            'repairs_agreement_number_seq',
            GREATEST(COALESCE(MAX(agreement_number), 0), 1),
            COALESCE(MAX(agreement_number), 0) >= 1
        )
        FROM repairs_repairrequest
        """
    )
    schema_editor.execute(
        """
        CREATE FUNCTION repairs_keep_agreement_number() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF OLD.agreement_number IS NOT NULL
                AND NEW.agreement_number IS DISTINCT FROM OLD.agreement_number
            THEN
                RAISE EXCEPTION 'An assigned repair agreement number cannot change'
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    schema_editor.execute(
        """
        CREATE TRIGGER repairs_keep_agreement_number
        BEFORE UPDATE OF agreement_number ON repairs_repairrequest
        FOR EACH ROW EXECUTE FUNCTION repairs_keep_agreement_number()
        """
    )


class Migration(migrations.Migration):
    dependencies = [
        ("repairs", "0013_repairrequest_agreement_metadata"),
    ]

    operations = [
        # Dropping and recreating the sequence could reuse numbers from deleted
        # repairs or rolled-back transactions.
        migrations.RunPython(create_agreement_number_sequence),
    ]
