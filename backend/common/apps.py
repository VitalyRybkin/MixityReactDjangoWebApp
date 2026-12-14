from django.apps import AppConfig


class CommonConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "common"

    def ready(self) -> None:
        from common.services.private_documents import connect_private_document_cleanup

        connect_private_document_cleanup()
