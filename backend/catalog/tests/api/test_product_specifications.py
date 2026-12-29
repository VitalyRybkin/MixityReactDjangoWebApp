from datetime import date
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APITestCase

from catalog.api.routes import ProductRoutes, QualityPassportRoutes
from catalog.api.serializers.prodcut_specification_serializer import (
    ProductSpecificationItemSerializer,
    ProductSpecificationReadSerializer,
)
from catalog.models import AppUnit, ProductSpecification
from catalog.tests.api.factories import (
    ProductFactory,
    ProductSpecificationFactory,
    ProductSpecNameFactory,
    QualityPassportFactory,
    SpecificationGroupFactory,
)

WEB_NOTE = (
    "Указанные характеристики действительны при температуре окружающей среды "
    "(20±2)°C, относительной влажности воздуха (60±10)%. При других "
    "температурно-влажностных условиях характеристики могут изменяться."
)
PASSPORT_NOTE = "На основании периодических испытаний."


class TestSpecificationConsumers(APITestCase):
    def setUp(self) -> None:
        self.client.force_authenticate(
            get_user_model().objects.create_superuser(username="spec")
        )
        self.day = date(2027, 1, 1)
        self.passport = QualityPassportFactory.create(issue_date=self.day)
        self.product = self.passport.product
        self.web_url = reverse(
            f"catalog:{ProductRoutes.SPECIFICATION.name}", args=[self.product.pk]
        )
        self.passport_url = reverse(
            f"catalog:{QualityPassportRoutes.DETAIL.name}", args=[self.passport.pk]
        )

    def row(self, title: str, **flags: Any) -> ProductSpecification:
        flags.setdefault("to_passport", True)
        return ProductSpecificationFactory.create(
            product=self.product,
            name=ProductSpecNameFactory.create(title=title, **flags),
            effective_from=self.day,
            value="Не более 0,5",
            passport_value="0,40",
            unit=None,
        )

    def web(self, day: date | None = None) -> dict:
        response = self.client.get(
            self.web_url, {"as_of": (day or self.day).isoformat()}
        )
        assert response.status_code == 200
        return response.json()

    def detail(self) -> dict:
        response = self.client.get(self.passport_url)
        assert response.status_code == 200
        return response.json()

    def test_consumers_and_common_contract(self) -> None:
        shared = self.row("Влажность", passport_full_width=True, passport_footnote=True)
        shared.unit = AppUnit.objects.create(title="%")
        shared.save()
        self.row("Сайт", to_passport=False, web_footnote=True)
        self.row("Паспорт", to_web=False)
        self.row("Скрыто", to_web=False, to_passport=False)
        common = dict(
            id=shared.pk,
            name="Влажность",
            value="Не более 0,5",
            unit="%",
            unit_display="%",
            to_web=True,
            to_passport=True,
        )
        assert ProductSpecificationItemSerializer(shared).data == common
        web = self.web()
        assert web["id"] == self.product.pk and web["title"] == self.product.title
        assert [s["name"] for s in web["specs"]] == ["Влажность", "Сайт"]
        group = shared.name.group
        assert web["specs"][0] == {
            **common,
            "web_footnote": False,
            "group": {"id": group.pk, "title": group.name, "order": group.order},
        }
        assert all(
            set(s) == set(common) | {"web_footnote", "group"} for s in web["specs"]
        )
        assert web["specs"][1]["unit"] is web["specs"][1]["unit_display"] is None
        assert web["specification_footnote"] == WEB_NOTE
        passport = self.detail()
        assert [s["name"] for s in passport["specifications"]] == [
            "Влажность",
            "Паспорт",
        ]
        assert passport["specifications"][0] == {
            **common,
            "passport_value": "0,40",
            "passport_full_width": True,
            "passport_footnote": True,
        }
        assert passport["specifications"][1]["unit_display"] is None
        assert passport["specification_footnote"] == PASSPORT_NOTE

    def test_footnotes_only_for_visible_rows(self) -> None:
        self.row("Обычный")
        self.row(
            "Скрыто",
            to_web=False,
            to_passport=False,
            web_footnote=True,
            passport_footnote=True,
        )
        for header in [" ТУ ", "Условное обозначение"]:
            self.row(header, to_web=False, passport_footnote=True)
        assert self.web()["specification_footnote"] is None
        assert self.detail()["specification_footnote"] is None
        self.row("Первый", web_footnote=True)
        assert self.web()["specification_footnote"] == WEB_NOTE
        assert self.detail()["specification_footnote"] is None
        self.row("Второй", passport_footnote=True)
        self.row("Третий", passport_footnote=True, web_footnote=True)
        assert self.web()["specification_footnote"] == WEB_NOTE
        assert self.detail()["specification_footnote"] == PASSPORT_NOTE

    def test_issue_date_and_as_of_select_one_complete_version(self) -> None:
        name = ProductSpecNameFactory.create(to_passport=True)
        for month, actual in enumerate(["0,1", "0,2", "0,15"], start=1):
            ProductSpecificationFactory.create(
                product=self.product,
                name=name,
                unit=None,
                effective_from=date(2027, month, 1),
                value=f"Норма {month}",
                passport_value=actual,
            )
        future = self.row("Позже", passport_footnote=True, web_footnote=True)
        future.effective_from = date(2027, 4, 1)
        future.save()
        assert self.web(date(2026, 12, 31))["specs"] == []
        for month, actual in enumerate(["0,1", "0,2", "0,15"], start=1):
            day = date(2027, month, 1 if month != 2 else 15)
            passport = (
                self.passport
                if month == 1
                else QualityPassportFactory.create(
                    product=self.product,
                    quantity=self.passport.quantity,
                    issue_date=day,
                )
            )
            result = self.client.get(
                reverse(
                    f"catalog:{QualityPassportRoutes.DETAIL.name}", args=[passport.pk]
                )
            ).json()
            [item] = result["specifications"]
            assert (item["value"], item["passport_value"]) == (f"Норма {month}", actual)
            assert result["specification_footnote"] is None
            web = self.web(day)
            assert [row["id"] for row in web["specs"]] == [item["id"]]
            assert web["specification_footnote"] is None
        ProductSpecification.objects.filter(
            product=self.product, name=name, effective_from=self.day
        ).update(passport_value="0")
        assert self.detail()["specifications"][0]["passport_value"] == "0"

    def test_group_order_and_direct_technical_description(self) -> None:
        self.row("B", group=SpecificationGroupFactory.create(order=2), order=1)
        group = SpecificationGroupFactory.create(order=1)
        self.row("A2", group=group, order=3)
        self.row("A1", group=group, order=2)
        self.row("Hidden", to_web=False, to_passport=False)
        web = self.web()
        assert [s["name"] for s in web["specs"]] == ["A1", "A2", "B"]
        assert [s["name"] for s in self.detail()["specifications"]] == ["B", "A1", "A2"]
        assert (
            ProductSpecificationReadSerializer(
                self.product, context={"as_of": self.day}
            ).data
            == web
        )
        assert self.client.get(self.web_url, {"as_of": "bad-date"}).status_code == 400
        with patch(
            "catalog.api.views.quality_passports.timezone.localdate",
            return_value=self.day,
        ):
            assert self.client.get(self.web_url).json() == web

    def test_equal_orders_keep_distinct_groups_contiguous_and_titles_current(
        self,
    ) -> None:
        first = SpecificationGroupFactory.create(name="Смесь", order=7)
        second = SpecificationGroupFactory.create(name="Смесь", order=7)
        SpecificationGroupFactory.create(name="Пустая", order=1)
        self.row(
            "Скрытый",
            group=SpecificationGroupFactory.create(order=2),
            to_web=False,
            to_passport=False,
            web_footnote=True,
        )
        self.row("B1", group=second, order=1)
        self.row("A2", group=first, order=2)
        self.row("B2", group=second, order=2)
        self.row("A1", group=first, order=1)
        self.row("A3", group=first, order=2)
        web = self.web()
        assert set(web) == {"id", "title", "specs", "specification_footnote"}
        assert web["specification_footnote"] is None
        assert [r["name"] for r in web["specs"]] == ["A1", "A2", "A3", "B1", "B2"]
        assert [r["group"] for r in web["specs"]] == [
            {"id": group.pk, "title": "Смесь", "order": 7}
            for group in (first, first, first, second, second)
        ]
        first.name = "Показатели сухой смеси"
        first.save(update_fields=["name"])
        assert [r["group"]["title"] for r in self.web()["specs"]] == [
            first.name
        ] * 3 + [second.name] * 2
        passport = self.detail()["specifications"]
        assert [r["name"] for r in passport] == ["B1", "A1", "A2", "B2", "A3"]
        assert all("group" not in r and "web_footnote" not in r for r in passport)

    def test_historical_rows_are_scoped_to_product_and_name_across_groups(self) -> None:
        other = ProductFactory.create()
        names = [
            ProductSpecNameFactory.create(
                group__order=order, order=order, to_passport=True, web_footnote=True
            )
            for order in (1, 2)
        ]
        for name in names:
            for product in (self.product, other):
                for month in (1, 2):
                    ProductSpecificationFactory.create(
                        product=product,
                        name=name,
                        unit=None,
                        effective_from=date(2027, month, 1),
                        value=f"{product.pk}/{name.pk}/{month}",
                        passport_value=f"actual {product.pk}/{name.pk}/{month}",
                    )
        for month in (1, 2):
            day = date(2027, month, 1)
            web = self.web(day)
            assert web["specification_footnote"] == WEB_NOTE
            assert [(r["group"]["id"], r["value"]) for r in web["specs"]] == [
                (n.group_id, f"{self.product.pk}/{n.pk}/{month}") for n in names
            ]
            assert all("passport_value" not in r for r in web["specs"])
            if month == 2:
                second = QualityPassportFactory.create(
                    product=self.product,
                    issue_date=day,
                    quantity=self.passport.quantity,
                )
                self.passport_url = reverse(
                    f"catalog:{QualityPassportRoutes.DETAIL.name}", args=[second.pk]
                )
            assert [
                (r["value"], r["passport_value"])
                for r in self.detail()["specifications"]
            ] == [(r["value"], "actual " + r["value"]) for r in web["specs"]]

    def test_header_only_rows_do_not_trigger_table_notes(self) -> None:
        for header in (" Условное обозначение ", "ТУ"):
            self.row(header, web_footnote=True, passport_footnote=True)
        web = self.web()
        assert len(web["specs"]) == 2
        assert web["specification_footnote"] is None
        assert self.detail()["specification_footnote"] is None
        row = self.row(
            "Срок хранения", passport_full_width=True, passport_footnote=True
        )
        row.passport_value = ""
        row.save()
        assert self.detail()["specification_footnote"] == PASSPORT_NOTE
        assert self.web()["specification_footnote"] is None

    def test_number_of_queries_is_constant(self) -> None:
        unit = AppUnit.objects.create(title="kg/m3")
        group = SpecificationGroupFactory.create()
        for size in (1, 20):
            for i in range(ProductSpecification.objects.count(), size):
                row = self.row(
                    str(i), group=group, web_footnote=True, passport_footnote=True
                )
                row.unit = unit
                row.save()
            with self.assertNumQueries(2):
                specs = self.web()["specs"]
                assert len(specs) == size
                assert {r["group"]["id"] for r in specs} == {group.pk}
            with self.assertNumQueries(4):
                assert len(self.detail()["specifications"]) == size

        for row in ProductSpecification.objects.select_related("name"):
            row.name.group = SpecificationGroupFactory.create()
            row.name.save(update_fields=["group"])
        with self.assertNumQueries(2):
            specs = self.web()["specs"]
            assert len(specs) == 20
            assert len({r["group"]["id"] for r in specs}) == 20
        with self.assertNumQueries(4):
            assert len(self.detail()["specifications"]) == 20

    def test_permissions(self) -> None:
        self.client.force_authenticate(None)
        for url in (self.web_url, self.passport_url):
            assert self.client.get(url).status_code == 401
        self.client.force_authenticate(
            get_user_model().objects.create_user(username="denied")
        )
        for url in (self.web_url, self.passport_url):
            assert self.client.get(url).status_code == 403

    def test_openapi_documents_consumer_fields(self) -> None:
        schema = SchemaGenerator().get_schema(public=True)
        schemas = schema["components"]["schemas"]
        for path, model in [
            ("/api/catalog/products/{id}/specification/", "ProductSpecificationRead"),
            ("/api/catalog/quality-passports/{id}/", "QualityPassportRead"),
        ]:
            response = schema["paths"][path]["get"]["responses"]["200"]
            ref = response["content"]["application/json"]["schema"]["$ref"]
            assert ref == f"#/components/schemas/{model}"
        for document, field, item in [
            ("ProductSpecificationRead", "specs", "WebSpecificationItem"),
            ("QualityPassportRead", "specifications", "PassportSpecificationItem"),
        ]:
            props = schemas[document]["properties"]
            assert props[field]["items"]["$ref"] == f"#/components/schemas/{item}"
            assert props["specification_footnote"]["nullable"]
        web = schemas["WebSpecificationItem"]["properties"]
        assert web["web_footnote"]["type"] == "boolean"
        assert web["group"]["readOnly"] is True
        assert web["group"]["allOf"] == [
            {"$ref": "#/components/schemas/SpecificationGroup"}
        ]
        group = schemas["SpecificationGroup"]["properties"]
        assert {k: v["type"] for k, v in group.items()} == {
            "id": "integer",
            "title": "string",
            "order": "integer",
        }
        assert all(field["readOnly"] for field in group.values())
        assert not any(key.startswith("passport_") for key in web)
        passport = schemas["PassportSpecificationItem"]["properties"]
        assert "group" not in passport and "web_footnote" not in passport
        assert passport["passport_value"]["type"] == "string"
        assert (
            passport["passport_footnote"]["type"]
            == passport["passport_full_width"]["type"]
            == "boolean"
        )
