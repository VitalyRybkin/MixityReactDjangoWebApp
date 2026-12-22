from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model

from catalog.api.routes import ProductRoutes
from catalog.tests.api.factories import ProductFactory
from core.tests.base_test_case import BaseAPIMixin
from core.tests.price_test_base import BasePriceContractMixin, SalePricesBaseTest
from order.tests.factories import ConstructionObjectFactory, OrderItemFactory


class TestSalePriceAPIListCreate(
    SalePricesBaseTest,
    BasePriceContractMixin,
):
    """
    Tests the list and create operations for sale price records within the
    catalog API test suite. Combines sale price test fixtures with shared API
    assertions to ensure that sale price records are handled consistently for
    retrieval, creation, and string representation checks.
    """

    __test__ = True

    pk_url_name = f"catalog:{ProductRoutes.PRODUCT_SALES_PRICES.name}"

    entity_name = "construction_object"

    def test_get_list(self) -> None:
        """Verify the list response matches the expected resource fields."""
        self._logger_header("SALE PRICE APILIST CREATE: GET LIST")
        self._get_list_logic()
        self._logger_success(
            "get_list", "Verify the list response matches the expected resource fields"
        )

    def test_creating_item_logic(self) -> None:
        """Verify valid input creates a resource."""
        self._logger_header("SALE PRICE APILIST CREATE: CREATING ITEM LOGIC")
        payload = self.payload_generator()
        self._create_logic(payload)
        self._logger_success(
            "creating_item_logic", "Verify valid input creates a resource"
        )

    def test_item_unique_fields(self) -> None:
        """Reject duplicate values for unique fields."""
        self._logger_header("SALE PRICE APILIST CREATE: ITEM UNIQUE FIELDS")
        payload = self.payload_generator()
        self._test_all_unique_fields(payload)
        self._logger_success(
            "item_unique_fields", "Reject duplicate values for unique fields"
        )

    def test_item_mandatory_fields(self) -> None:
        """Reject requests that omit required fields."""
        self._logger_header("SALE PRICE APILIST CREATE: ITEM MANDATORY FIELDS")
        payload = self.payload_generator()
        self._test_all_mandatory_fields(payload)
        self._logger_success(
            "item_mandatory_fields", "Reject requests that omit required fields"
        )

    def test_str_method(self) -> None:
        """Verify the model string representation."""
        self._logger_header("SALE PRICE APILIST CREATE: STR METHOD")
        str_method_output = f"{self.obj.product.name} - {self.obj.construction_object.name} - {self.obj.date}"
        self._str_method_logic(str_method_output)
        self._logger_success("str_method", "Verify the model string representation")

    def test_independent_prices_for_same_customer(self) -> None:
        assert self.url is not None
        customer = self.obj.construction_object.customer
        other = ConstructionObjectFactory.create(customer=customer)
        response = self.client.post(
            self.url,
            {
                "construction_object": other.pk,
                "date": self.obj.date,
                "sale_price": str(self.obj.sale_price),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotEqual(response.data["id"], self.obj.pk)
        self.assertEqual(response.data["construction_object"]["id"], other.pk)
        self.assertEqual(
            response.data["customer"], {"id": customer.pk, "name": customer.name}
        )
        self._get_prices_filtered_by(self.obj.pk)
        older = self.factory.create(
            product=self.obj.product,
            construction_object=other,
            date=self.obj.date - timedelta(days=1),
        )
        history = self.client.get(self.url, {"construction_object": other.pk})
        self.assertEqual(
            [row["id"] for row in history.data["results"]],
            [response.data["id"], older.pk],
        )

    def test_customer_history_includes_only_its_objects_and_requested_product(
        self,
    ) -> None:
        self._logger_header(
            "SALE PRICE APILIST CREATE: CUSTOMER HISTORY INCLUDES ONLY ITS OBJECTS AND REQUESTED PRODUCT"
        )
        assert self.url is not None
        customer = self.obj.construction_object.customer
        other = ConstructionObjectFactory.create(customer=customer)
        same_date = self.factory.create(
            product=self.obj.product, construction_object=other, date=self.obj.date
        )
        older = self.factory.create(
            product=self.obj.product,
            construction_object=other,
            date=self.obj.date - timedelta(days=1),
        )
        self.factory.create(
            product=ProductFactory.create(),
            construction_object=other,
            date=self.obj.date,
        )
        self.factory.create(
            product=self.obj.product,
            construction_object=ConstructionObjectFactory.create(),
            date=self.obj.date,
        )

        response = self.client.get(self.url, {"customer": customer.pk})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 3)
        rows = response.data["results"]
        self.assertEqual(
            [row["id"] for row in rows], [same_date.pk, self.obj.pk, older.pk]
        )
        self.assertEqual(
            [row["construction_object"]["id"] for row in rows],
            [other.pk, self.obj.construction_object_id, other.pk],
        )
        self.assertTrue(all(row["customer"]["id"] == customer.pk for row in rows))
        self._logger_success(
            "customer_history_includes_only_its_objects_and_requested_product",
            "Limit price history to the customer's objects and requested product",
        )

    def test_customer_history_paginates_across_objects(self) -> None:
        self._logger_header(
            "SALE PRICE APILIST CREATE: CUSTOMER HISTORY PAGINATES ACROSS OBJECTS"
        )
        assert self.url is not None
        customer = self.obj.construction_object.customer
        other = ConstructionObjectFactory.create(customer=customer)
        for days in range(1, 11):
            self.factory.create(
                product=self.obj.product,
                construction_object=other,
                date=self.obj.date + timedelta(days=days),
            )
        response = self.client.get(self.url, {"customer": customer.pk, "page": 2})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 11)
        self.assertEqual([row["id"] for row in response.data["results"]], [self.obj.pk])
        self._logger_success(
            "customer_history_paginates_across_objects",
            "Paginate customer price history across construction objects",
        )

    def test_history_requires_one_valid_filter(self) -> None:
        self._logger_header(
            "SALE PRICE APILIST CREATE: HISTORY REQUIRES ONE VALID FILTER"
        )
        assert self.url is not None
        customer = self.obj.construction_object.customer_id
        for query in (
            {},
            {"customer": ""},
            {"customer": "bad"},
            {"customer": 0},
            {"customer": -1},
            {
                "customer": customer,
                "construction_object": self.obj.construction_object_id,
            },
            {"construction_object": "bad"},
            {"construction_object": 0},
        ):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(self.url, query).status_code, 400)
        self._logger_success(
            "history_requires_one_valid_filter",
            "Require exactly one valid customer or construction object filter",
        )

    def test_create_requires_an_object_even_with_a_customer(self) -> None:
        self._logger_header(
            "SALE PRICE APILIST CREATE: CREATE REQUIRES AN OBJECT EVEN WITH A CUSTOMER"
        )
        assert self.url is not None
        customer = self.obj.construction_object.customer_id
        payload = {"date": self.obj.date, "customer": customer, "sale_price": "10.00"}
        response = self.client.post(self.url, payload, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("construction_object", response.data["errors"])
        self._logger_success(
            "create_requires_an_object_even_with_a_customer",
            "Require a construction object even when a customer is supplied",
        )

    def test_write_requires_price_permissions(self) -> None:
        self._logger_header(
            "SALE PRICE APILIST CREATE: WRITE REQUIRES PRICE PERMISSIONS"
        )
        assert self.url is not None
        self.client.force_authenticate(
            user=get_user_model().objects.create_user(username="no-prices")
        )
        self.assertEqual(
            self.client.post(
                self.url, self.payload_generator(), format="json"
            ).status_code,
            403,
        )
        self._logger_success(
            "write_requires_price_permissions",
            "Reject price creation without permission",
        )

    def test_duplicate_date_product_construction_object_returns_400(self) -> None:
        """Test that duplicate date, product, and construction object returns 400."""
        self._logger_header(
            "SALE PRICE APILIST CREATE: DUPLICATE DATE PRODUCT CONSTRUCTION OBJECT RETURNS 400"
        )
        payload = {
            "date": self.obj.date,
            "construction_object": self.obj.construction_object_id,
            "sale_price": "9999.99",
        }

        self._duplicated_date_product_entity_name_returns_400(payload)
        self._logger_success(
            "duplicate_date_product_construction_object_returns_400",
            "Verify duplicate date product construction object returns 400",
        )

    def test_same_date_construction_object_different_product_allowed(self) -> None:
        """Test same date/construction object is allowed for another product."""
        self._logger_header(
            "SALE PRICE APILIST CREATE: SAME DATE CONSTRUCTION OBJECT DIFFERENT PRODUCT ALLOWED"
        )
        product = ProductFactory.create()

        payload = {
            "date": self.obj.date,
            "construction_object": self.obj.construction_object_id,
            "sale_price": "9999.99",
        }

        self._same_date_entity_name_different_product_allowed(
            payload,
            product.pk,
        )
        self._logger_success(
            "same_date_construction_object_different_product_allowed",
            "Verify same date construction object different product allowed",
        )

    def payload_generator(self) -> dict:
        """Build valid request data from the resource fixture."""
        construction_object = ConstructionObjectFactory.create()

        temp = self.factory.build(
            product=self.obj.product,
            construction_object=construction_object,
        )

        return {
            "date": temp.date,
            "construction_object": construction_object.pk,
            "sale_price": str(temp.sale_price),
        }


class TestSalePriceRetrieveUpdate(SalePricesBaseTest, BaseAPIMixin):
    """
    Tests the retrieve and update operations for sale price records within the
    catalog API test suite. Combines sale price test fixtures with shared API
    assertions to ensure that sale price records are handled consistently for
    retrieval, update, and string representation checks.
    """

    __test__ = True

    pk_url_name = f"catalog:{ProductRoutes.SALES_PRICE_DETAIL.name}"

    def test_retrieve_update_logic(self) -> None:
        """Verify retrieval returns the requested resource."""
        self._logger_header("SALE PRICE RETRIEVE UPDATE: RETRIEVE UPDATE LOGIC")
        self._retrieve_object_by_id()
        self._logger_success(
            "retrieve_update_logic", "Verify retrieval returns the requested resource"
        )

    def test_not_found_error(self) -> None:
        """Return HTTP 404 for a nonexistent resource."""
        self._logger_header("SALE PRICE RETRIEVE UPDATE: NOT FOUND ERROR")
        self._retrieve_object_by_id_not_found()
        self._logger_success(
            "not_found_error", "Return HTTP 404 for a nonexistent resource"
        )

    def test_patch_logic(self) -> None:
        """Verify a partial update succeeds."""
        self._logger_header("SALE PRICE RETRIEVE UPDATE: PATCH LOGIC")
        payload = {"sale_price": "1000"}
        self._patch_logic_success(payload)
        self._logger_success("patch_logic", "Verify a partial update succeeds")

    def test_update_validates_date_within_the_existing_object(self) -> None:
        self._logger_header(
            "SALE PRICE RETRIEVE UPDATE: UPDATE VALIDATES DATE WITHIN THE EXISTING OBJECT"
        )
        assert self.url is not None
        previous = self.factory.create(
            product=self.obj.product,
            construction_object=self.obj.construction_object,
            date=self.obj.date - timedelta(days=1),
        )
        response = self.client.patch(self.url, {"date": previous.date}, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("date", response.data["errors"])
        response = self.client.put(
            self.url, {"date": self.obj.date, "sale_price": "100.25"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data["construction_object"]["id"], self.obj.construction_object_id
        )
        self.assertEqual(response.data["sale_price"], "100.25")
        previous.refresh_from_db()
        self.assertEqual(previous.date, self.obj.date - timedelta(days=1))
        self._logger_success(
            "update_validates_date_within_the_existing_object",
            "Reject duplicate dates within the existing construction object",
        )

    def test_price_edits_and_deletion_preserve_recorded_order_prices(self) -> None:
        self._logger_header(
            "SALE PRICE RETRIEVE UPDATE: PRICE EDITS AND DELETION PRESERVE RECORDED ORDER PRICES"
        )
        assert self.url is not None
        site = self.obj.construction_object
        item = OrderItemFactory.create(
            product=self.obj.product,
            order__customer=site.customer,
            order__customer_object=site,
            price_at_sale=Decimal("125.50"),
            price_at_purchase=Decimal("80.25"),
        )
        response = self.client.patch(self.url, {"sale_price": "200.00"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        item.refresh_from_db()
        self.assertEqual(item.price_at_sale, Decimal("125.50"))
        self.assertEqual(item.price_at_purchase, Decimal("80.25"))
        self._logger_success(
            "price_edits_and_deletion_preserve_recorded_order_prices",
            "Preserve recorded order prices after editing and deleting a sale price",
        )

    def test_updates_and_deletes_require_permissions(self) -> None:
        self._logger_header(
            "SALE PRICE RETRIEVE UPDATE: UPDATES AND DELETES REQUIRE PERMISSIONS"
        )
        assert self.url is not None
        self.client.force_authenticate(
            user=get_user_model().objects.create_user(username="no-edit")
        )
        response = self.client.patch(self.url, {"sale_price": "99.00"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.delete(self.url).status_code, 403)
        self._logger_success(
            "updates_and_deletes_require_permissions",
            "Reject price updates and deletions without permission",
        )

    def test_delete_logic(self) -> None:
        """Verify resource deletion succeeds."""
        self._logger_header("SALE PRICE RETRIEVE UPDATE: DELETE LOGIC")
        self._delete_logic()
        self._logger_success("delete_logic", "Verify resource deletion succeeds")

    def test_nonexistent_parent_returns_404(self) -> None:
        """Verify nonexistent parent returns 404."""
        self._logger_header(
            "SALE PRICE RETRIEVE UPDATE: NONEXISTENT PARENT RETURNS 404"
        )
        self._nonexistent_parent_visibility_logic()
        self._logger_success(
            "nonexistent_parent_returns_404", "Verify nonexistent parent returns 404"
        )

    def test_str_method(self) -> None:
        """Verify the model string representation."""
        self._logger_header("SALE PRICE RETRIEVE UPDATE: STR METHOD")
        price = self.obj
        expected = (
            f"{price.product.name} - {price.construction_object.name} - {price.date}"
        )
        self._str_method_logic(expected)
        self._logger_success("str_method", "Verify the model string representation")
