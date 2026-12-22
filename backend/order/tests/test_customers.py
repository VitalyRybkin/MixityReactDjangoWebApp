from datetime import timedelta
from typing import Any, Dict

from django.contrib.auth import get_user_model
from django.urls import reverse

from catalog.tests.api.factories import SalePriceHistoryFactory
from catalog.tests.api.test_products import BaseTestPriceHistory
from core.tests.base_test_case import BaseAPIContractMixin, BaseAPIMixin
from core.tests.utils import FieldSpec
from order.models import Customer
from order.routes import ConstructionObjectsRoutes, CustomerRoutes
from order.tests.factories import ConstructionObjectFactory, CustomerFactory


class CustomerBaseTest:

    model = Customer
    factory = CustomerFactory
    fields_map = {
        "id": FieldSpec("id", int),
        "name": FieldSpec("name", str, unique=True),
        "organization": FieldSpec("organization", str),
        "address": FieldSpec("address", str),
        "email": FieldSpec("email", str),
        "phone": FieldSpec("phone", str),
        "isActive": FieldSpec("is_active", bool),
    }


class TestCustomerAPIList(CustomerBaseTest, BaseAPIMixin):
    __test__ = True
    url_name = f"order_customers:{CustomerRoutes.LIST_CREATE.name}"

    def test_get_list(self) -> None:
        """Test the logic for retrieving a list of customers."""
        self._get_list_logic()

    def test_creating_item_logic(self) -> None:
        """Test the logic for creating a customer item."""
        payload = self.payload_generator()
        self._create_logic(payload)

    def test_item_unique_fields(self) -> None:
        """Test the logic for ensuring unique fields in customer creation."""
        payload = self.payload_generator()
        self._test_all_unique_fields(payload)

    def test_item_mandatory_fields(self) -> None:
        """Test the logic for ensuring mandatory fields in customer creation."""
        payload = self.payload_generator()
        self._test_all_mandatory_fields(payload)

    def test_active_customer(self) -> None:
        """Test the logic for ensuring active customers are only returned in the list."""
        self._assert_active_only_in_list()

    def test_str_method(self) -> None:
        """Test the string representation of a customer."""
        c = self.obj
        self._str_method_logic(f"Заказчик: {c.name}")

    def payload_generator(self) -> Dict[str, Any]:
        """Generates a payload for customer creation tests."""
        temp = self.factory.build()

        return {
            "name": temp.name,
            "organization": temp.organization,
            "address": temp.address,
            "phone": str(temp.phone),
            "email": temp.email,
            "is_active": temp.is_active,
        }


class TestConstructionObjectPriceHistory(
    BaseTestPriceHistory,
    BaseAPIContractMixin,
):
    """Order form prices are scoped to one construction object."""

    __test__ = True
    pk_url_name = f"order_customers:{ConstructionObjectsRoutes.PRICES.name}"
    factory = SalePriceHistoryFactory
    price_context_factory = ConstructionObjectFactory
    context_field = "construction_object"

    def get_url_kwargs(self) -> dict[str, int]:
        return {"pk": self.obj.construction_object_id}

    def test_with_add_order_permission_returns_200(self) -> None:
        self._with_add_order_permission_logic()

    def test_with_change_order_permission_returns_200(self) -> None:
        self._with_change_order_permission_logic()

    def test_with_view_order_permission_returns_200(self) -> None:
        self._with_view_order_permission_logic()

    def test_latest_prices_never_fall_back_to_sibling_objects(self) -> None:
        assert self.url is not None
        sibling = ConstructionObjectFactory.create(
            customer=self.obj.construction_object.customer
        )
        other = self.factory.create(construction_object=sibling)
        newer = self.factory.create(
            product=self.obj.product,
            construction_object=sibling,
            date=self.obj.date + timedelta(days=1),
        )
        self.assertEqual(self.client.get(self.url).data, [])
        query = {"products": [self.obj.product_id, other.product_id]}
        response = self.client.get(self.url, query)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data], [self.obj.pk])
        response = self.client.get(self.get_detail_url(sibling.pk), query)
        self.assertEqual([row["id"] for row in response.data], [newer.pk, other.pk])

    def test_order_permission_is_required(self) -> None:
        assert self.url is not None
        self.client.force_authenticate(
            user=get_user_model().objects.create_user(username="no-orders")
        )
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_cannot_delete_object_with_prices(self) -> None:
        site = self.obj.construction_object
        url = reverse(
            f"order_customers:{ConstructionObjectsRoutes.DETAIL.name}",
            kwargs={"pk": site.customer_id, "object_pk": site.pk},
        )
        response = self.client.delete(url)
        self.assertEqual(response.status_code, 400, response.data)
        site.refresh_from_db()
        self.obj.refresh_from_db()
