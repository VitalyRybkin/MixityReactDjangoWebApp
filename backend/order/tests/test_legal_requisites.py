from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Field
from rest_framework import status

from core.models.legal_requisites_mixin import LEGAL_REQUISITES_FIELDS
from core.tests.base_test_case import BaseAPIMixin
from order.models import Client, Customer
from order.routes import ClientRoutes, CustomerRoutes
from order.serializers.order_serializers.create_order_serializers import (
    OrderReadSerializer,
)
from order.tests.factories import ClientFactory, CustomerFactory

VALID_REQUISITES = {
    "legal_address": "Москва, ул. Правовая, д. 10",
    "inn": "0123456789",
    "kpp": "0123A5001",
    "ogrn": "0123456789012",
    "bank_name": "Тестовый банк",
    "bank_bik": "012345678",
    "bank_account": "01234567890123456789",
    "correspondent_account": "00123456789012345678",
    "signer_name": "Иванов Иван Иванович",
    "signer_position": "Генеральный директор",
    "signer_authority": "Устав",
}

INVALID_IDENTIFIERS = {
    "inn": "12345678901",
    "kpp": "0123А5001",  # Cyrillic letter А.
    "ogrn": "12345678901234",
    "bank_bik": "01234567a",
    "bank_account": "0123456789012345678",
    "correspondent_account": "0123456789012345678A",
}


CONTACT_ADDRESS = "Москва, ул. Контактная, д. 5"
UPDATED_LEGAL_ADDRESS = "Москва, ул. Правовая, д. 12"


class LegalRequisitesTestsMixin(BaseAPIMixin):
    __test__ = False

    order_party_field: str

    def _create_party_with_requisites(self) -> Client | Customer:
        return self.factory.create(address=CONTACT_ADDRESS, **VALID_REQUISITES)

    def _assert_requisites(
        self, data: dict[str, Any], expected: dict[str, str]
    ) -> None:
        self.assertEqual(
            {field: data.get(field) for field in expected},
            expected,
        )

    def _assert_saved_requisites(
        self, party: Client | Customer, expected: dict[str, str]
    ) -> None:
        party.refresh_from_db()
        self.assertEqual({field: getattr(party, field) for field in expected}, expected)

    def test_existing_party_has_blank_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: EXISTING PARTY")
        self.obj.full_clean()
        expected = dict.fromkeys(VALID_REQUISITES, "")
        self._assert_saved_requisites(self.obj, expected)
        response = self.client.get(self.get_detail_url(self.obj.pk))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self._assert_requisites(response.data, expected)
        self._logger_success("Detail", "Existing party has empty requisites")

    def test_create_without_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: OPTIONAL ON CREATE")
        payload = {"name": self.factory.build().name, "phone": ""}
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        expected = dict.fromkeys(VALID_REQUISITES, "")
        self._assert_saved_requisites(
            self.model.objects.get(pk=response.data["id"]), expected
        )
        self._assert_requisites(response.data, expected)
        self._logger_success("Create", "All requisites are optional")

    def test_create_with_valid_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: CREATE")
        payload = {
            "name": self.factory.build().name,
            "phone": "",
            "address": CONTACT_ADDRESS,
            **VALID_REQUISITES,
        }
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        party = self.model.objects.get(pk=response.data["id"])
        party.full_clean()
        self.assertEqual(party.address, CONTACT_ADDRESS)
        self._assert_saved_requisites(party, VALID_REQUISITES)
        self._assert_requisites(response.data, VALID_REQUISITES)
        self._logger_success(
            "Create", "Requisites saved as strings, including leading zeros"
        )

    def test_detail_returns_saved_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: DETAIL")
        party = self._create_party_with_requisites()
        response = self.client.get(self.get_detail_url(party.pk))
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertEqual(response.data["address"], CONTACT_ADDRESS)
        self._assert_requisites(response.data, VALID_REQUISITES)
        self._logger_success("Detail", "Contact address and full requisites returned")

    def test_put_updates_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: PUT")
        party = self._create_party_with_requisites()
        updates = {"inn": "001234567890", "ogrn": "001234567890123"}
        response = self.client.put(
            self.get_detail_url(party.pk),
            {"name": party.name, "phone": "", **updates},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        expected = {**VALID_REQUISITES, **updates}
        self._assert_saved_requisites(party, expected)
        self._assert_requisites(response.data, updates)
        self._logger_success("PUT", "12-digit INN and 15-digit OGRNIP saved")

    def test_patch_preserves_omitted_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: PATCH PRESERVES OMITTED FIELDS")
        party = self._create_party_with_requisites()
        updates = {"signer_authority": "Доверенность"}
        response = self.client.patch(
            self.get_detail_url(party.pk), updates, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        expected = {**VALID_REQUISITES, **updates}
        self._assert_saved_requisites(party, expected)
        self.assertEqual(party.address, CONTACT_ADDRESS)
        self._assert_requisites(response.data, expected)
        self._logger_success(
            "PATCH", "Omitted requisites, including legal address, preserved"
        )

    def test_patch_updates_legal_address(self) -> None:
        self._logger_header("LEGAL REQUISITES: PATCH LEGAL ADDRESS")
        party = self._create_party_with_requisites()
        updates = {"legal_address": UPDATED_LEGAL_ADDRESS}
        response = self.client.patch(
            self.get_detail_url(party.pk), updates, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self._assert_saved_requisites(party, {**VALID_REQUISITES, **updates})
        self.assertEqual(party.address, CONTACT_ADDRESS)
        self._assert_requisites(response.data, updates)
        self._logger_success(
            "PATCH", "Legal address updated independently of contact address"
        )

    def test_patch_clears_bank_account(self) -> None:
        self._logger_header("LEGAL REQUISITES: PATCH CLEAR BANK ACCOUNT")
        party = self._create_party_with_requisites()
        updates = {"bank_account": ""}
        response = self.client.patch(
            self.get_detail_url(party.pk), updates, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self._assert_saved_requisites(party, {**VALID_REQUISITES, **updates})
        self._assert_requisites(response.data, updates)
        self._logger_success("PATCH", "Empty string cleared the bank account")

    def test_patch_clears_legal_address(self) -> None:
        self._logger_header("LEGAL REQUISITES: PATCH CLEAR LEGAL ADDRESS")
        party = self._create_party_with_requisites()
        updates = {"legal_address": ""}
        response = self.client.patch(
            self.get_detail_url(party.pk), updates, format="json"
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self._assert_saved_requisites(party, {**VALID_REQUISITES, **updates})
        self.assertEqual(party.address, CONTACT_ADDRESS)
        self._assert_requisites(response.data, updates)
        self._logger_success("PATCH", "Empty string cleared the legal address")

    def test_rejects_invalid_nonempty_identifiers(self) -> None:
        self._logger_header("LEGAL REQUISITES: INVALID IDENTIFIERS")
        invalid = self.factory.build(phone="", **INVALID_IDENTIFIERS)
        with self.assertRaises(ValidationError) as raised:
            invalid.full_clean()
        self.assertCountEqual(raised.exception.message_dict, INVALID_IDENTIFIERS)

        response = self.client.post(
            self.url,
            {"name": invalid.name, "phone": "", **INVALID_IDENTIFIERS},
            format="json",
        )
        self.assertEqual(
            response.status_code, status.HTTP_400_BAD_REQUEST, response.data
        )
        messages = []
        for name, errors in raised.exception.message_dict.items():
            field = self.model._meta.get_field(name)
            assert isinstance(field, Field)
            messages.append(f"{field.verbose_name}: {errors[0]}")
        self.assertEqual(response.data["messages"], messages)
        self.assertFalse(self.model.objects.filter(name=invalid.name).exists())
        self._logger_success("Validation", "All six invalid identifiers rejected")

    def test_view_only_user_cannot_modify_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: VIEW-ONLY PERMISSIONS")
        party = self._create_party_with_requisites()
        detail = self.get_detail_url(party.pk)
        viewer = get_user_model().objects.create_user(username="requisites-viewer")
        self._add_permissions(viewer, self._get_view_permissions())
        self.client.force_authenticate(user=viewer)
        self.assertEqual(self.client.get(detail).status_code, status.HTTP_200_OK)
        payload = {
            "name": self.factory.build().name,
            "phone": "",
            "inn": "",
            "legal_address": "",
        }
        for method, url in (
            ("post", self.url),
            ("patch", detail),
            ("put", detail),
            ("delete", detail),
        ):
            with self.subTest(method=method):
                request = getattr(self.client, method)
                response = request(url, payload, format="json")
                self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self._assert_saved_requisites(party, VALID_REQUISITES)
        self.assertTrue(party.is_active)
        self._logger_success("Permissions", "View permission does not allow changes")

    def test_soft_delete_preserves_and_does_not_expose_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: ARCHIVE")
        party = self._create_party_with_requisites()
        detail = self.get_detail_url(party.pk)
        response = self.client.delete(detail)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertIs(response.data["isActive"], False)
        self.assertFalse(VALID_REQUISITES.keys() & response.data.keys())
        self.assertEqual(self.client.get(detail).status_code, status.HTTP_404_NOT_FOUND)
        self._assert_saved_requisites(party, VALID_REQUISITES)
        self.assertFalse(party.is_active)
        self._logger_success(
            "Archive", "Stored requisites preserved and omitted from response"
        )

    def test_list_does_not_expose_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: LIST FIELD VISIBILITY")
        party = self._create_party_with_requisites()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        self.assertCountEqual(
            [row["id"] for row in response.data], [self.obj.pk, party.pk]
        )
        for row in response.data:
            with self.subTest(pk=row["id"]):
                self.assertFalse(VALID_REQUISITES.keys() & row.keys())
        self._logger_success(
            "List", "Requisites excluded for both blank and populated parties"
        )

    def test_nested_order_does_not_expose_requisites(self) -> None:
        self._logger_header("LEGAL REQUISITES: NESTED ORDER FIELD VISIBILITY")
        party = self._create_party_with_requisites()
        field = OrderReadSerializer().fields[self.order_party_field]
        data = field.to_representation(party)
        self.assertEqual(data["id"], party.pk)
        self.assertFalse(VALID_REQUISITES.keys() & data.keys())
        self._logger_success("Order", "Nested party fields exclude requisites")


class TestCustomerLegalRequisites(LegalRequisitesTestsMixin):
    __test__ = True

    model = Customer
    factory = CustomerFactory
    url_name = f"order_customers:{CustomerRoutes.LIST_CREATE.name}"
    pk_url_name = f"order_customers:{CustomerRoutes.DETAIL.name}"
    order_party_field = "customer"

    def test_requisites_field_names_include_legal_address(self) -> None:
        self._logger_header("LEGAL REQUISITES: FIELD NAMES")
        self.assertCountEqual(LEGAL_REQUISITES_FIELDS, VALID_REQUISITES)
        self._logger_success(
            "Field names", "Shared requisites include the legal address"
        )


class TestClientLegalRequisites(LegalRequisitesTestsMixin):
    __test__ = True

    model = Client
    factory = ClientFactory
    url_name = f"order_clients:{ClientRoutes.LIST_CREATE.name}"
    pk_url_name = f"order_clients:{ClientRoutes.DETAIL.name}"
    order_party_field = "client"
