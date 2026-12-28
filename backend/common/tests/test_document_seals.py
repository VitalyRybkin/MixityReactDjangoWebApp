from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from PIL import Image
from rest_framework.test import APITestCase

from catalog.tests.api.factories import QualityPassportFactory
from order.models import Client, Order
from order.serializers.client_serializers import ClientListSerializer
from order.tests.factories import OrderFactory, OrderItemFactory


class DocumentSealTests(APITestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(self.settings(SEALS_DIR=Path(directory.name)))
        self.path = Path(directory.name) / "mishenkin.png"
        Image.new("RGBA", (30, 30)).save(self.path)
        self.user = get_user_model().objects.create_user(username="seal-test")
        self.passport = QualityPassportFactory.create()
        self.order = OrderFactory.create(status=Order.Status.CREATED)
        self.passport_url = f"/api/common/quality-passports/{self.passport.pk}/seal/"
        self.poa_url = f"/api/common/powers-of-attorney/{self.order.pk}/seal/"

    def grant(self, app: str, permission: str) -> None:
        self.user.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=permission)
        )
        self.client.force_authenticate(self.user)

    def test_passport_permission_does_not_grant_order_export(self) -> None:
        self.assertIn(self.client.get(self.passport_url).status_code, (401, 403))
        self.grant("catalog", "view_qualitypassport")
        response = self.client.get(self.passport_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, self.path.read_bytes())
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(self.poa_url).status_code, 403)

    def test_exporter_only_sees_linked_created_order_passports(self) -> None:
        self.grant("order", "export_order")
        self.assertEqual(self.client.get(self.poa_url).content, self.path.read_bytes())
        self.assertEqual(self.client.get(self.passport_url).status_code, 404)
        OrderItemFactory.create(
            order=self.order,
            product=self.passport.product,
            quality_passport=self.passport,
        )
        self.assertEqual(self.client.get(self.passport_url).status_code, 200)
        Order.objects.filter(pk=self.order.pk).update(status=Order.Status.DRAFT)
        self.assertEqual(self.client.get(self.passport_url).status_code, 404)

    def test_invalid_or_missing_png_fails_printing(self) -> None:
        self.grant("order", "export_order")
        self.path.write_bytes(b"invalid")
        self.assertEqual(self.client.get(self.poa_url).status_code, 400)
        self.path.unlink()
        self.assertEqual(self.client.get(self.poa_url).status_code, 400)

    def test_client_seal_flag_depends_on_signer(self) -> None:
        for name, eligible in (
            ("МИШЕНЬКИН Е.А.", True),
            ("Мишенькина", False),
            ("", False),
        ):
            client = Client(signer_name=name)
            self.assertEqual(
                ClientListSerializer().get_has_agreement_seal(client), eligible
            )
