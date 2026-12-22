from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils.http import content_disposition_header
from drf_spectacular.generators import SchemaGenerator
from PIL import Image
from pypdf import PdfReader
from rest_framework.test import APIClient, APITestCase, APITransactionTestCase

from core.tests.utils import TestLoggerMixin
from order.models import Client
from order.tests.factories import (
    ClientFactory,
    ConstructionObjectFactory,
    CustomerFactory,
    RentalContractFactory,
)
from repairs.models import RepairCompany
from repairs.models.repair_request import (
    RepairPart,
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.routes import RepairRequestRoutes
from repairs.services.repair_agreement import _agreement_data
from repairs.services.repair_agreement_pdf import TITLE, render_agreement_pdf
from repairs.views.repair_agreement_views import agreement_download_filename

AGREEMENT_DATE = date(2026, 12, 2)


def agreement_url(repair: RepairRequest) -> str:
    """Resolve the print endpoint for a repair request."""
    return reverse(
        f"repairs:{RepairRequestRoutes.PRINT_AGREEMENT.name}", kwargs={"pk": repair.pk}
    )


def make_claimant() -> Client:
    """Create a claimant with the details needed to print an agreement."""
    return ClientFactory.create(
        organization="ООО «Потерпевший»",
        signer_name="Петров Пётр Петрович",
        bank_account="01234567890123456789",
        signer_authority="Устав",
        legal_address="Юридический адрес потерпевшего",
    )


def make_repair(location: str = "site") -> RepairRequest:
    """Create a repair with both rebillable and excluded items."""
    customer = CustomerFactory.create(
        organization="ООО «Ответственное лицо»",
        signer_name="Иванов Иван Иванович",
        signer_position="Генеральный директор",
    )
    repair = RepairRequest.objects.create(
        location=location,
        is_after_return=location == "workshop",
        construction_object=ConstructionObjectFactory.create(
            customer=customer, name="Строительный объект", address="Адрес эксплуатации"
        ),
        rental_contract=RentalContractFactory.create(
            customer=customer, contract_number="АР-42", contract_date=date(2026, 1, 15)
        ),
    )
    service = RepairService.objects.create(
        name="Замена муфты", description="Проверка <узла> & сборка"
    )
    part = RepairPart.objects.create(name="Хомут силовой")
    excluded = RepairPart.objects.create(name="Неперевыставляемая позиция")
    RepairSpecification.objects.create(
        repair_request=repair,
        service=service,
        quantity=Decimal("1.50"),
        price_per_item=Decimal("2.45"),
        is_rebillable=True,
        rebill_amount=Decimal("3.68"),
    )
    RepairSpecification.objects.create(
        repair_request=repair,
        part=part,
        quantity=Decimal("2.50"),
        price_per_item=Decimal("1.33"),
        is_rebillable=True,
        rebill_amount=Decimal("3.33"),
    )
    RepairSpecification.objects.create(
        repair_request=repair,
        part=excluded,
        quantity=1,
        price_per_item=999,
    )
    return repair


def pdf_text(pdf: bytes) -> str:
    """Extract PDF text and normalize whitespace for assertions."""
    return " ".join(
        text
        for page in PdfReader(BytesIO(pdf)).pages
        for text in page.extract_text().split()
    )


class TestRepairAgreementAPI(TestLoggerMixin, APITestCase):
    """Check print validation and agreement PDF content."""

    def setUp(self) -> None:
        """Create the repair and claimant fixtures and authenticate the API client."""
        self.repair = make_repair()
        self.claimant = make_claimant()
        self.url = agreement_url(self.repair)
        self.user = get_user_model().objects.create_superuser(username="agreement-test")
        self.client.force_authenticate(self.user)
        self.payload = {
            "agreement_date": AGREEMENT_DATE.isoformat(),
            "agreement_claimant": self.claimant.pk,
        }

    def assert_metadata_is_empty(self) -> None:
        """Verify that a rejected print leaves all agreement fields unset."""
        self.repair.refresh_from_db()
        self.assertIsNone(self.repair.agreement_number)
        self.assertIsNone(self.repair.agreement_date)
        self.assertIsNone(self.repair.agreement_claimant_id)

    def test_company_seal_is_optional_in_downloaded_pdf(self) -> None:
        self.claimant.signer_name = "Мишенькин Иван Иванович"
        self.claimant.signer_position = "Генеральный директор"
        self.claimant.save(update_fields=["signer_name", "signer_position"])
        with TemporaryDirectory() as directory:
            path = Path(directory) / "mishenkin.png"
            Image.new("RGBA", (30, 20), (0, 0, 255, 128)).save(path)
            with (
                patch("repairs.services.repair_agreement.COMPANY_SEAL_PATH", path),
                patch(
                    "repairs.services.repair_agreement.reserve_agreement_number",
                    return_value=(self.repair, 42),
                ),
            ):
                reference_signature_line: str | None = None
                for payload, expected_images in (
                    (self.payload, 0),
                    ({**self.payload, "with_seal": False}, 0),
                    ({**self.payload, "with_seal": True}, 1),
                ):
                    with self.subTest(payload=payload):
                        response = self.client.post(self.url, payload, format="json")
                        self.assertEqual(response.status_code, 200)
                        pages = PdfReader(BytesIO(response.content)).pages
                        self.assertEqual(
                            sum(len(page.images) for page in pages), expected_images
                        )
                        title_baselines: list[float] = []
                        signature_baselines: list[float] = []
                        signature_lines: list[str] = []

                        def collect_baselines(
                            text: str,
                            cm: list[float],
                            tm: list[float],
                            _font: object,
                            _font_size: float,
                        ) -> None:
                            baseline = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
                            if text.strip() == "Генеральный директор":
                                title_baselines.append(baseline)
                            elif text.strip().startswith("________________"):
                                signature_baselines.append(baseline)
                                signature_lines.append(text.split(maxsplit=1)[0])

                        for page in pages:
                            page.extract_text(visitor_text=collect_baselines)
                        self.assertEqual(len(title_baselines), 2)
                        self.assertEqual(len(signature_baselines), 2)
                        self.assertAlmostEqual(
                            title_baselines[0], title_baselines[1], places=3
                        )
                        self.assertAlmostEqual(
                            signature_baselines[0], signature_baselines[1], places=3
                        )
                        if reference_signature_line is None:
                            reference_signature_line = signature_lines[0]
                        self.assertEqual(
                            signature_lines, [reference_signature_line] * 2
                        )
                        self.assertGreater(title_baselines[0], signature_baselines[0])

    def test_requested_seal_rejects_other_signers_and_unavailable_png(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "mishenkin.png"
            with patch("repairs.services.repair_agreement.COMPANY_SEAL_PATH", path):
                payload = {**self.payload, "with_seal": True}
                Image.new("RGB", (10, 10)).save(path)
                response = self.client.post(self.url, payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("with_seal", response.data["errors"])

                self.claimant.signer_name = "Мишенькин Иван Иванович"
                self.claimant.save(update_fields=["signer_name"])
                path.unlink()
                response = self.client.post(self.url, payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("with_seal", response.data["errors"])
                path.write_bytes(b"Invalid PNG")
                response = self.client.post(self.url, payload, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn("with_seal", response.data["errors"])
        self.assert_metadata_is_empty()

    def test_denies_unauthenticated_and_ordinary_crud_users(self) -> None:
        """Anonymous users and ordinary repair editors cannot print."""
        self._logger_header("REPAIR AGREEMENT: PRINT PERMISSION")
        self.client.force_authenticate(None)
        self.assertEqual(
            self.client.post(self.url, self.payload, format="json").status_code, 401
        )
        editor = get_user_model().objects.create_user(username="ordinary-editor")
        editor.user_permissions.add(
            *Permission.objects.filter(
                content_type__app_label="repairs",
                codename__in=[
                    "view_repairrequest",
                    "change_repairrequest",
                    "add_repairrequest",
                ],
            )
        )
        self.client.force_authenticate(editor)
        response = self.client.post(
            self.url, self.payload, format="json", HTTP_ACCEPT="application/pdf"
        )
        self.assertEqual(response.status_code, 403, response.data)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assert_metadata_is_empty()
        self._logger_success(
            "Print permission",
            "Anonymous users and ordinary repair editors cannot print",
        )

    def test_get_is_not_a_preview_and_unknown_repair_returns_404(self) -> None:
        """GET is rejected and printing an unknown repair returns 404."""
        self._logger_header("REPAIR AGREEMENT: ENDPOINT METHODS AND LOOKUP")
        self.assertEqual(self.client.get(self.url).status_code, 405)
        missing = reverse(
            f"repairs:{RepairRequestRoutes.PRINT_AGREEMENT.name}", kwargs={"pk": 999999}
        )
        self.assertEqual(
            self.client.post(missing, self.payload, format="json").status_code, 404
        )
        self.assert_metadata_is_empty()
        self._logger_success(
            "Endpoint methods and lookup",
            "GET is rejected and printing an unknown repair returns 404",
        )

    def test_rejects_missing_invalid_and_new_archived_claimants_and_invalid_dates(
        self,
    ) -> None:
        """The endpoint rejects invalid dates and unavailable claimants."""
        self._logger_header("REPAIR AGREEMENT: REQUEST FIELDS")
        archived = ClientFactory.create(is_active=False)
        for payload, field in (
            ({"agreement_date": AGREEMENT_DATE.isoformat()}, "agreement_claimant"),
            ({**self.payload, "agreement_claimant": 999999}, "agreement_claimant"),
            ({**self.payload, "agreement_claimant": archived.pk}, "agreement_claimant"),
            ({**self.payload, "agreement_claimant": None}, "agreement_claimant"),
            ({**self.payload, "agreement_date": "2026-02-31"}, "agreement_date"),
            ({"agreement_claimant": self.claimant.pk}, "agreement_date"),
        ):
            with self.subTest(payload=payload):
                response = self.client.post(
                    self.url, payload, format="json", HTTP_ACCEPT="application/pdf"
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data["errors"])
                self.assertEqual(response["Content-Type"], "application/json")
        self.assert_metadata_is_empty()
        self._logger_success(
            "Request fields",
            "The endpoint rejects invalid dates and unavailable claimants",
        )

    def test_rejects_repairs_without_rebillable_lines(self) -> None:
        """A repair without rebillable items cannot be printed."""
        self._logger_header("REPAIR AGREEMENT: REBILLABLE ITEMS")
        self.repair.specifications.update(is_rebillable=False, rebill_amount=0)
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("specifications", response.data["errors"])
        self.assert_metadata_is_empty()
        self._logger_success(
            "Rebillable items", "A repair without rebillable items cannot be printed"
        )

    def test_invalid_logistics_context_does_not_reserve_agreement_number(self) -> None:
        # A logistics operation must have a valid repair company.
        with (
            patch(
                "repairs.services.repair_agreement.reserve_agreement_number"
            ) as reserve,
            patch("repairs.services.repair_agreement.render_agreement_pdf") as render,
        ):
            for logistics_type in RepairRequest.LogisticsType.values:
                with self.subTest(logistics_type=logistics_type):
                    self.repair.logistics_type = logistics_type
                    self.repair.save(update_fields=["logistics_type"])
                    response = self.client.post(
                        self.url,
                        self.payload,
                        format="json",
                        HTTP_ACCEPT="application/pdf",
                    )
                    self.assertEqual(response.status_code, 400, response.data)
                    self.assertEqual(response["Content-Type"], "application/json")
                    self.assertIn("repair_company", response.data["errors"])
                    self.assert_metadata_is_empty()
            reserve.assert_not_called()
            render.assert_not_called()

    def test_agreement_preserves_zero_service_quantity_and_exact_fractional_unit_price(
        self,
    ) -> None:
        service_item = self.repair.specifications.get(service__isnull=False)
        service_item.quantity = Decimal("2.75")
        service_item.price_per_item = Decimal("20.00")
        service_item.rebill_amount = Decimal("5.50")
        service_item.save(update_fields=["quantity", "price_per_item", "rebill_amount"])
        RepairSpecification.objects.create(
            repair_request=self.repair,
            service=service_item.service,
            quantity=0,
            price_per_item=Decimal("20.00"),
            is_rebillable=True,
            rebill_amount=Decimal("2.00"),
        )

        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        self.assertEqual(
            [
                (line.quantity, line.unit_price, line.amount)
                for line in data.lines
                if line.category == "service"
            ],
            [
                (Decimal("2.75"), Decimal("2.00"), Decimal("5.50")),
                (Decimal("0"), None, Decimal("2.00")),
            ],
        )
        self.assertEqual(data.total, Decimal("10.83"))
        self.assertIn("2,75 2,00 5,50", pdf_text(render_agreement_pdf(data, 42)))

    def test_rejects_invalid_quantities_on_positive_reimbursement_lines(self) -> None:
        """Invalid quantities prevent printing a line with reimbursement."""
        self._logger_header("REPAIR AGREEMENT: INVALID AMOUNTS")
        for quantity in (0, -1):
            with self.subTest(quantity=quantity):
                self.repair.specifications.filter(
                    is_rebillable=True, part__isnull=False
                ).update(quantity=quantity)
                response = self.client.post(self.url, self.payload, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("specifications", response.data["errors"])
        self.assert_metadata_is_empty()
        self._logger_success("Invalid amounts", "Invalid quantities are rejected")

    def test_zero_reimbursement_does_not_reserve_an_agreement_number(self) -> None:
        self.repair.specifications.update(rebill_amount=0)
        with patch(
            "repairs.services.repair_agreement.reserve_agreement_number"
        ) as reserve:
            response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["errors"]["specifications"],
            "Сумма возмещения должна быть больше нуля.",
        )
        self.assert_metadata_is_empty()
        reserve.assert_not_called()

    def test_pdf_shows_partial_reimbursement_with_exact_or_total_only_rows(
        self,
    ) -> None:
        work = self.repair.specifications.get(service__isnull=False)
        part = self.repair.specifications.get(part__name="Хомут силовой")
        work.quantity = Decimal("3.00")
        work.price_per_item = Decimal("100.00")
        work.rebill_amount = Decimal("200.00")
        work.save(update_fields=["quantity", "price_per_item", "rebill_amount"])
        part.quantity = Decimal("2.00")
        part.price_per_item = None
        part.rebill_amount = Decimal("45.50")
        part.save(update_fields=["quantity", "price_per_item", "rebill_amount"])
        RepairSpecification.objects.create(
            repair_request=self.repair,
            service=RepairService.objects.create(name="Услуга с нулевым возмещением"),
            quantity=1,
            price_per_item=Decimal("50.00"),
            is_rebillable=True,
        )

        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        self.assertEqual(
            [(line.unit_price, line.amount) for line in data.lines],
            [(None, Decimal("200.00")), (Decimal("22.75"), Decimal("45.50"))],
        )
        self.assertEqual(data.total, sum(line.amount for line in data.lines))
        text = pdf_text(render_agreement_pdf(data, 42))
        self.assertIn("Замена муфты Проверка <узла> & сборка 3,00 - 200,00", text)
        self.assertIn("Хомут силовой 2,00 22,75 45,50", text)
        self.assertIn("возмещение установлено за всю позицию", text)
        self.assertIn("Итого к возмещению: 245,50 руб.", text)
        for excluded in ("100,00", "66,67", "Услуга с нулевым возмещением"):
            self.assertNotIn(excluded, text)

    def test_rejects_missing_or_inconsistent_responsible_customer(self) -> None:
        """Missing or conflicting customer relationships block printing."""
        self._logger_header("REPAIR AGREEMENT: CUSTOMER VALIDATION")
        self.repair.rental_contract = RentalContractFactory.create()
        self.repair.save(update_fields=["rental_contract"])
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("rental_contract", response.data["errors"])

        self.repair.construction_object = None
        self.repair.rental_contract = None
        self.repair.save(update_fields=["construction_object", "rental_contract"])
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("customer", response.data["errors"])
        self.assert_metadata_is_empty()
        self._logger_success(
            "Customer validation",
            "Missing or conflicting customer relationships block printing",
        )

    def test_prints_without_a_rental_contract(self) -> None:
        company = RepairCompany.objects.create(
            name="Ремонтная компания", is_active=True
        )
        self.repair.rental_contract = None
        contexts = [
            (RepairRequest.Location.SITE, False, None),
            (RepairRequest.Location.WORKSHOP, True, None),
            (RepairRequest.Location.SITE, False, RepairRequest.LogisticsType.PICKUP),
        ]
        with patch(
            "repairs.services.repair_agreement.reserve_agreement_number",
            return_value=(self.repair, 42),
        ):
            for location, is_after_return, logistics_type in contexts:
                with self.subTest(location=location, logistics_type=logistics_type):
                    self.repair.location = location
                    self.repair.is_after_return = is_after_return
                    self.repair.logistics_type = logistics_type
                    self.repair.repair_company = company if logistics_type else None
                    self.repair.save()

                    response = self.client.post(self.url, self.payload, format="json")

                    self.assertEqual(response.status_code, 200)
                    text = pdf_text(response.content)
                    self.assertIn("переданного «Ответственному лицу».", text)
                    self.assertIn("ООО «Ответственное лицо»", text)
                    self.assertIn("Адрес эксплуатации", text)
                    self.assertNotIn("Договор аренды оборудования", text)
                    self.assertNotIn("АР-42", text)
                    self.assertNotIn("15.01.2026", text)

    def test_rejects_missing_required_document_identity(self) -> None:
        """Missing required party details block printing."""
        self._logger_header("REPAIR AGREEMENT: PARTY IDENTITY")
        self.claimant.signer_name = ""
        self.claimant.save(update_fields=["signer_name"])
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("agreement_claimant", response.data["errors"])
        self.assert_metadata_is_empty()
        self._logger_success(
            "Party identity", "Missing required party details block printing"
        )

    def test_legacy_repair_resolves_customer_from_either_existing_relation(
        self,
    ) -> None:
        """Either existing rental relationship identifies the customer for a legacy repair."""
        self._logger_header("REPAIR AGREEMENT: LEGACY CUSTOMER LOOKUP")
        construction = self.repair.construction_object
        contract = self.repair.rental_contract
        assert construction is not None and contract is not None
        for object_link, contract_link in ((construction, None), (None, contract)):
            with self.subTest(construction=object_link, contract=contract_link):
                self.repair.construction_object = object_link
                self.repair.rental_contract = contract_link
                self.repair.save(
                    update_fields=["construction_object", "rental_contract"]
                )
                data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
                self.assertEqual(data.customer.pk, construction.customer_id)
                self.assertEqual(data.construction_object, object_link)
                self.assertEqual(data.contract, contract_link)
        self._logger_success(
            "Legacy customer lookup",
            "Either existing rental relationship identifies the customer for a legacy repair",
        )

    def test_pdf_contents_cyrillic_totals_and_optional_requisites(self) -> None:
        """The PDF preserves Cyrillic text, exact totals, and supplied requisites."""
        self._logger_header("REPAIR AGREEMENT: PDF TEXT AND DECIMAL TOTALS")
        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        self.assertEqual(
            [line.amount for line in data.lines], [Decimal("3.68"), Decimal("3.33")]
        )
        self.assertEqual(data.total, Decimal("7.01"))
        pdf = render_agreement_pdf(data, 42)
        self.assertIn(b"/FontFile2", pdf)
        text = pdf_text(pdf)
        for value in (
            f"{TITLE} № 42",
            "02.12.2026",
            "ООО «Потерпевший»",
            "в лице Петрова П.П., действующего на основании Устава",
            "ООО «Ответственное лицо»",
            "в лице Генерального директора Иванова И.И.",
            "а по отдельности «Сторона»",
            "АР-42 от 15.01.2026",
            "Адрес эксплуатации",
            "Замена муфты",
            "Проверка <узла> & сборка",
            "Хомут силовой",
            "1,50",
            "3,68",
            "3,33",
            "7,01",
            "Итого к возмещению: 7,01 руб.",
            "2. УСЛОВИЯ ВОЗМЕЩЕНИЯ УЩЕРБА",
            "2.1. «Ответственное лицо» возмещает «Потерпевшему» ущерб "
            "в сумме 7 руб. 01 коп. (Семь рублей 01 копейка) (Без НДС) путём "
            "перечисления денежных средств на расчётный счёт «Потерпевшего».",
            "2.2. Обязательства по возмещению ущерба считаются исполненными с момента "
            "зачисления денежных средств на расчётный счёт «Потерпевшего».",
            "Юридический адрес потерпевшего",
            "Банковские реквизиты",
            "01234567890123456789",
        ):
            with self.subTest(text=value):
                self.assertIn(value, text)
        # The object name is intentionally omitted, but its address stays in the PDF.
        self.assertNotIn("Объект эксплуатации оборудования", text)
        self.assertNotIn("Строительный объект", text)
        self.assertIn("Адрес эксплуатации оборудования", text)
        self.assertNotIn("Неперевыставляемая позиция", text)
        self.assertNotIn("Наименование банка", text)
        self.assertNotIn("БИК", text)
        self._logger_success(
            "PDF content",
            "The PDF preserves Cyrillic text, exact totals, and supplied requisites",
        )

    def test_pdf_classifies_and_numbers_each_table_independently(self) -> None:
        """Works and parts are grouped by their relations and numbered independently."""
        self._logger_header("REPAIR AGREEMENT: SPECIFICATION TABLES")
        work = self.repair.specifications.get(service__isnull=False)
        part = self.repair.specifications.get(part__name="Хомут силовой")
        for item, name in ((work.service, "Запасная часть X"), (part.part, "Монтаж Y")):
            assert item is not None
            item.name = name
            item.save(update_fields=["name"])
        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        self.assertEqual([line.category for line in data.lines], ["service", "part"])
        text = pdf_text(render_agreement_pdf(data, 42))
        headers = "№ Наименование Кол-во Цена за ед., руб. Сумма, руб."
        self.assertIn(f"Выполненные работы: {headers} 1 Запасная часть X", text)
        self.assertIn(f"Запасные части: {headers} 1 Монтаж Y", text)
        self.assertEqual(text.count(headers), 2)
        self.assertEqual(text.count("Итого к возмещению:"), 1)
        self.assertNotIn("Неперевыставляемая позиция", text)
        self._logger_success(
            "Specification tables",
            "Works and parts are grouped by their relations and numbered independently",
        )

    def test_pdf_omits_empty_categories(self) -> None:
        """The PDF omits the heading and table for an empty category."""
        self._logger_header("REPAIR AGREEMENT: EMPTY TABLE CATEGORIES")
        for works_only in (True, False):
            with self.subTest(works_only=works_only):
                eligible = self.repair.specifications.exclude(
                    part__name="Неперевыставляемая позиция"
                )
                eligible.filter(service__isnull=works_only).update(
                    is_rebillable=False, rebill_amount=0
                )
                eligible.filter(service__isnull=not works_only).update(
                    is_rebillable=True, rebill_amount=1
                )
                data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
                text = pdf_text(render_agreement_pdf(data, 42))
                self.assertEqual(text.count("Наименование Кол-во"), 1)
                self.assertEqual(text.count("Итого к возмещению:"), 1)
                self.assertEqual("Выполненные работы:" in text, works_only)
                self.assertEqual("Запасные части:" in text, not works_only)
        self._logger_success(
            "Empty table categories",
            "The PDF omits the heading and table for an empty category",
        )

    def test_pdf_formats_rubles_and_kopecks_with_correct_inflection(self) -> None:
        """Rubles and kopecks use the expected formatting and inflection."""
        self._logger_header("REPAIR AGREEMENT: CURRENCY WORDING")
        self.repair.specifications.update(is_rebillable=False, rebill_amount=0)
        for total, formatted in (
            (
                "2895.00",
                "2 895 руб. 00 коп. (Две тысячи восемьсот девяносто пять рублей 00 копеек)",
            ),
            ("1.02", "1 руб. 02 коп. (Один рубль 02 копейки)"),
            ("2.11", "2 руб. 11 коп. (Два рубля 11 копеек)"),
        ):
            with self.subTest(total=total):
                self.repair.specifications.filter(service__isnull=False).update(
                    is_rebillable=True, quantity=1, rebill_amount=Decimal(total)
                )
                data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
                self.assertIn(formatted, pdf_text(render_agreement_pdf(data, 42)))
        self._logger_success(
            "Currency wording",
            "Rubles and kopecks use the expected formatting and inflection",
        )

    def test_pdf_omits_unspecified_authority_and_includes_inspection_act(self) -> None:
        """The PDF omits blank signing authority and includes the inspection act wording."""
        # Both signers must have no authority document; otherwise the second
        # signer's requisites can legitimately appear in the PDF preamble.
        self._logger_header("REPAIR AGREEMENT: AUTHORITY AND INSPECTION ACT")
        self.claimant.signer_authority = ""
        self.claimant.save(update_fields=["signer_authority"])
        construction = self.repair.construction_object
        assert construction is not None
        customer = construction.customer
        customer.signer_authority = ""
        customer.save(update_fields=["signer_authority"])

        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        document = pdf_text(render_agreement_pdf(data, 42))

        self.assertIn("в лице Петрова П.П.", document)
        self.assertIn("в лице Генерального директора Иванова И.И.", document)
        self.assertIn("2.1. «Ответственное лицо» возмещает", document)

        # When neither signer has a stated authority document, the preamble
        # must not invent one. Inspect only the preamble: the remainder may
        # contain user-provided requisites and repair descriptions.
        preamble = document.split("02.12.2026", 1)[1].split("1. ПРЕДМЕТ СОГЛАШЕНИЯ", 1)[
            0
        ]
        self.assertNotIn("основание полномочий", preamble)
        self.assertNotIn("на основании", preamble)

        # The agreed version of clause 1.1 explicitly cites article 1064
        # of the Civil Code and the inspection act. The act is intentional,
        # not an authority document for either signer.
        subject = document.split("1. ПРЕДМЕТ СОГЛАШЕНИЯ", 1)[1].split("1.2.", 1)[0]
        self.assertIn("ст. 1064 Гражданского кодекса", subject)
        self.assertIn("акта осмотра", subject)
        self._logger_success(
            "Authority and inspection act",
            "The PDF omits blank signing authority and includes the inspection act wording",
        )

    def test_rejects_missing_bank_account_before_reserving_number(self) -> None:
        """The endpoint rejects a blank claimant account before reserving a number."""
        self._logger_header("REPAIR AGREEMENT: MISSING CLAIMANT BANK ACCOUNT")
        self.claimant.bank_account = " "
        self.claimant.save(update_fields=["bank_account"])
        with patch(
            "repairs.services.repair_agreement.reserve_agreement_number"
        ) as reserve:
            response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(
            response.data["errors"]["agreement_claimant"],
            "Укажите расчётный счёт выбранного потерпевшего.",
        )
        self.assert_metadata_is_empty()
        reserve.assert_not_called()
        self._logger_success(
            "Claimant bank account",
            "The endpoint rejects a blank claimant account before reserving a number",
        )

    def test_long_descriptions_and_repeated_table_headers(self) -> None:
        """Long descriptions and specification tables retain their content and repeat headers across pages."""
        self._logger_header("REPAIR AGREEMENT: MULTI-PAGE PDF")
        item = self.repair.specifications.get(service__isnull=False)
        service = item.service
        assert service is not None
        service.description = (
            "Очень подробное описание выполненных работ. " * 120
            + "Конец длинного описания."
        )
        service.save(update_fields=["description"])
        part_id = self.repair.specifications.get(part__name="Хомут силовой").part_id
        RepairSpecification.objects.bulk_create(
            [
                RepairSpecification(
                    repair_request=self.repair,
                    part_id=part_id,
                    quantity=1,
                    price_per_item=1,
                    is_rebillable=True,
                    rebill_amount=1,
                )
                for _ in range(60)
            ]
        )
        document = render_agreement_pdf(
            _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk), 42
        )
        pages = PdfReader(BytesIO(document)).pages
        self.assertGreaterEqual(len(pages), 4)
        texts = [page.extract_text() for page in pages]
        for marker in ("Очень подробное описание", "Хомут силовой"):
            table_pages = [text for text in texts if marker in text]
            self.assertGreater(len(table_pages), 1)
            self.assertTrue(all("Наименование" in text for text in table_pages))
        self.assertEqual(pdf_text(document).count("Хомут силовой"), 61)
        self.assertIn("Конец длинного описания.", pdf_text(document))
        self.assertIn("ПОДПИСИ СТОРОН", pages[-1].extract_text())
        self._logger_success(
            "Pagination",
            "Long descriptions and specification tables retain their content and repeat headers across pages",
        )


class TestRepairAgreementOpenAPI(TestLoggerMixin, SimpleTestCase):
    """Check download filenames and the documented print contract."""

    def test_filename_uses_customer_object_and_date(self) -> None:
        """The filename includes the customer, site, and agreement date."""
        self._logger_header("REPAIR AGREEMENT: DOWNLOAD FILENAME")
        self.assertEqual(
            agreement_download_filename("АСП ресурс", "ЖК Огни", AGREEMENT_DATE),
            "Ущерб_АСП ресурс_ЖК Огни_от_02.12.2026.pdf",
        )
        self._logger_success(
            "Download filename",
            "The filename includes the customer, site, and agreement date",
        )

    def test_filename_uses_fallback_without_object(self) -> None:
        """The filename uses the expected fallback when no site is linked."""
        self._logger_header("REPAIR AGREEMENT: FILENAME WITHOUT SITE")
        self.assertEqual(
            agreement_download_filename("АСП ресурс", None, AGREEMENT_DATE),
            "Ущерб_АСП ресурс_Без объекта_от_02.12.2026.pdf",
        )
        self._logger_success(
            "Filename without site",
            "The filename uses the expected fallback when no site is linked",
        )

    def test_documents_pdf_and_error_responses(self) -> None:
        """The schema documents the binary download, request fields, and JSON errors."""
        self._logger_header("REPAIR AGREEMENT: OPENAPI")
        schema = SchemaGenerator().get_schema(public=True)
        assert schema is not None
        path = next(path for path in schema["paths"] if path.endswith("/agreement/"))
        operation = schema["paths"][path]["post"]
        self.assertIn("replacements", operation["description"])
        self.assertIn("positive reimbursement total", operation["description"])
        responses = operation["responses"]
        self.assertEqual(
            responses["200"]["content"]["application/pdf"]["schema"],
            {"type": "string", "format": "binary"},
        )
        self.assertIn("Content-Disposition", responses["200"]["headers"])
        for code in ("400", "401", "403", "404", "500"):
            self.assertIn("application/json", responses[code]["content"])
        request_name = operation["requestBody"]["content"]["application/json"][
            "schema"
        ]["$ref"].split("/")[-1]
        request = schema["components"]["schemas"][request_name]
        self.assertCountEqual(
            request["required"], ["agreement_date", "agreement_claimant"]
        )
        self._logger_success(
            "OpenAPI",
            "The schema documents the binary download, request fields, and JSON errors",
        )


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL agreement sequence and row locks",
)
class TestPostgresRepairAgreementPrinting(TestLoggerMixin, APITransactionTestCase):
    """Exercise the print endpoint against the real PostgreSQL sequence."""

    def setUp(self) -> None:
        """Create the repair and claimant fixtures and authenticate the API client."""
        self.repair = make_repair()
        self.claimant = make_claimant()
        self.user = get_user_model().objects.create_user(username="agreement-printer")
        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="repairs",
                content_type__model="repairrequest",
                codename="print_repairrequest_claim",
            )
        )
        self.client.force_authenticate(self.user)
        self.payload = {
            "agreement_date": AGREEMENT_DATE.isoformat(),
            "agreement_claimant": self.claimant.pk,
        }

    def sequence_state(self) -> tuple[int, bool]:
        """Read the sequence state without reserving a number."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT last_value, is_called FROM repairs_agreement_number_seq"
            )
            return cursor.fetchone()

    def test_each_operation_can_issue_and_reprint_after_api_updates(self) -> None:
        self.user.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="repairs",
                content_type__model="repairrequest",
                codename="change_repairrequest",
            )
        )
        operation_types = [None, *RepairRequest.LogisticsType.values]
        for logistics_type in operation_types:
            with self.subTest(logistics_type=logistics_type):
                repair = make_repair()
                repair.logistics_type = logistics_type
                repair.repair_company = RepairCompany.objects.create(
                    name=f"Repair company {logistics_type}"
                )
                repair.created_by = self.user
                repair.save(
                    update_fields=["logistics_type", "repair_company", "created_by"]
                )
                repair.full_clean()

                number = self.print_agreement(repair, "Итого к возмещению: 7,01 руб.")
                sequence_after_issue = self.sequence_state()
                self.assertEqual(self.print_agreement(repair), number)
                self.assertEqual(self.sequence_state(), sequence_after_issue)
                repair.full_clean()

                detail_url = reverse(
                    f"repairs:{RepairRequestRoutes.DETAIL.name}",
                    kwargs={"pk": repair.pk},
                )
                items = list(repair.specifications.order_by("pk"))
                for transition, next_type in enumerate(operation_types, start=1):
                    is_put = transition % 2 == 0
                    method = self.client.put if is_put else self.client.patch
                    with self.subTest(next_type=next_type, method=method.__name__):
                        specs = []
                        for item in items:
                            row: dict[str, int | str] = {"id": item.pk}
                            if is_put:
                                row.update(
                                    quantity=str(item.quantity),
                                    price_per_item=str(item.price_per_item),
                                )
                            if item.service_id is not None:
                                row["rebill_amount"] = f"{6 + transition}.67"
                            specs.append(row)
                        response = method(
                            detail_url,
                            {
                                "logistics_type": next_type,
                                "repair_company": repair.repair_company_id,
                                "specifications": specs,
                            },
                            format="json",
                        )
                        self.assertEqual(response.status_code, 200, response.data)
                        repair.refresh_from_db()
                        self.assertEqual(repair.logistics_type, next_type)
                        repair.full_clean()
                        self.assertEqual(
                            list(
                                repair.specifications.order_by("pk").values_list(
                                    "pk", flat=True
                                )
                            ),
                            [item.pk for item in items],
                        )
                        self.assertEqual(
                            self.print_agreement(
                                repair,
                                f"Итого к возмещению: {10 + transition},00 руб.",
                            ),
                            number,
                        )
                        self.assertEqual(self.sequence_state(), sequence_after_issue)

    def test_zero_reimbursement_does_not_consume_a_sequence_value(self) -> None:
        sequence = self.sequence_state()
        self.repair.specifications.update(rebill_amount=0)
        response = self.client.post(
            agreement_url(self.repair), self.payload, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("specifications", response.data["errors"])
        self.repair.refresh_from_db()
        self.assertIsNone(self.repair.agreement_number)
        self.assertEqual(self.sequence_state(), sequence)

    def test_zero_amounts_block_reprint_and_preserve_number(self) -> None:
        number = self.print_agreement(self.repair)
        sequence = self.sequence_state()
        self.repair.specifications.update(rebill_amount=0)

        response = self.client.post(
            agreement_url(self.repair),
            {**self.payload, "agreement_date": "2026-12-03"},
            format="json",
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("specifications", response.data["errors"])
        self.assertTrue(self.repair.specifications.filter(is_rebillable=True).exists())
        self.repair.refresh_from_db()
        self.assertEqual(self.repair.agreement_number, number)
        self.assertEqual(self.repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(self.repair.agreement_claimant_id, self.claimant.pk)
        self.assertEqual(self.sequence_state(), sequence)

    def print_agreement(self, repair: RepairRequest, *expected_text: str) -> int:
        """Print a repair agreement and check the response and saved number."""
        response = self.client.post(
            agreement_url(repair),
            self.payload,
            format="json",
            HTTP_ACCEPT="application/pdf",
        )
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        repair.refresh_from_db()
        number = repair.agreement_number
        assert number is not None
        # The number remains in the document and database, not in the filename.
        construction = repair.construction_object
        if construction is not None:
            customer_name = construction.customer.name
            object_name = construction.name
        else:
            contract = repair.rental_contract
            assert contract is not None
            customer_name = contract.customer.name
            object_name = None
        agreement_date = self.payload["agreement_date"]
        assert isinstance(agreement_date, str)
        expected_filename = agreement_download_filename(
            customer_name,
            object_name,
            date.fromisoformat(agreement_date),
        )
        self.assertEqual(
            response["Content-Disposition"],
            content_disposition_header(True, expected_filename),
        )
        self.assertIn("filename*=", response["Content-Disposition"])
        text = pdf_text(response.content)
        for value in (TITLE, f"№ {number}", *expected_text):
            self.assertIn(value, text)
        return number

    def test_first_and_repeated_prints_use_one_number_and_save_changes(self) -> None:
        """Reprinting saves the updated date and claimant with the original number."""
        self._logger_header("REPAIR AGREEMENT: ISSUE AND REPRINT")
        initial = self.print_agreement(self.repair)
        self.assertEqual(self.repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(self.repair.agreement_claimant_id, self.claimant.pk)
        sequence = self.sequence_state()
        replacement = ClientFactory.create(
            organization="ООО «Новый потерпевший»",
            signer_name="Новый Подписант",
            bank_account="01234567890123456789",
        )
        self.payload = {
            "agreement_date": "2026-12-03",
            "agreement_claimant": replacement.pk,
        }
        self.assertEqual(
            self.print_agreement(self.repair, "03.12.2026", "ООО «Новый потерпевший»"),
            initial,
        )
        self.assertEqual(self.repair.agreement_date, date(2026, 12, 3))
        self.assertEqual(self.repair.agreement_claimant_id, replacement.pk)
        self.assertEqual(self.sequence_state(), sequence)
        self._logger_success(
            "Issue and reprint",
            "Reprinting saves the updated date and claimant with the original number",
        )

    def test_workshop_and_archived_saved_claimant_can_be_printed(self) -> None:
        """A workshop repair can be reprinted with its saved archived claimant."""
        self._logger_header("REPAIR AGREEMENT: WORKSHOP AND ARCHIVED CLAIMANT")
        workshop = make_repair("workshop")
        number = self.print_agreement(workshop)
        self.claimant.is_active = False
        self.claimant.save(update_fields=["is_active"])
        self.assertEqual(self.print_agreement(workshop), number)
        response = self.client.post(
            agreement_url(self.repair), self.payload, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("agreement_claimant", response.data["errors"])
        self._logger_success(
            "Workshop and archived claimant",
            "A workshop repair can be reprinted with its saved archived claimant",
        )

    def test_removing_rebillable_lines_blocks_pdf_without_clearing_metadata(
        self,
    ) -> None:
        """Removing rebillable items blocks printing and preserves agreement metadata."""
        self._logger_header("REPAIR AGREEMENT: REBILLING REMOVED")
        number = self.print_agreement(self.repair)
        sequence = self.sequence_state()
        self.repair.specifications.update(is_rebillable=False, rebill_amount=0)
        response = self.client.post(
            agreement_url(self.repair), self.payload, format="json"
        )
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("specifications", response.data["errors"])
        self.repair.refresh_from_db()
        self.assertEqual(self.repair.agreement_number, number)
        self.assertEqual(self.repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(self.repair.agreement_claimant_id, self.claimant.pk)
        self.assertEqual(self.sequence_state(), sequence)
        self._logger_success(
            "Rebilling removed",
            "Removing rebillable items blocks printing and preserves agreement metadata",
        )

    def test_pdf_failure_keeps_first_and_repeated_generation_atomic(self) -> None:
        """A failed first print or reprint leaves the repair metadata intact."""
        self._logger_header("REPAIR AGREEMENT: RENDER ROLLBACK")
        url = agreement_url(self.repair)
        before = self.sequence_state()
        with patch(
            "repairs.services.repair_agreement.render_agreement_pdf",
            side_effect=RuntimeError("PDF failed"),
        ):
            response = self.client.post(url, self.payload, format="json")
            self.assertEqual(response.status_code, 500)
        self.repair.refresh_from_db()
        self.assertIsNone(self.repair.agreement_number)
        self.assertIsNone(self.repair.agreement_date)
        self.assertIsNone(self.repair.agreement_claimant_id)
        self.assertNotEqual(self.sequence_state(), before)
        gap = self.sequence_state()[0]
        self.assertGreater(self.print_agreement(self.repair), gap)

        before = self.sequence_state()
        number = self.repair.agreement_number
        replacement = ClientFactory.create(
            organization="Другой потерпевший",
            signer_name="Новый Подписант",
            bank_account="01234567890123456789",
        )
        with patch(
            "repairs.services.repair_agreement.render_agreement_pdf",
            side_effect=RuntimeError("PDF failed"),
        ):
            response = self.client.post(
                url,
                {"agreement_date": "2026-12-03", "agreement_claimant": replacement.pk},
                format="json",
            )
            self.assertEqual(response.status_code, 500)
        self.repair.refresh_from_db()
        self.assertEqual(self.repair.agreement_number, number)
        self.assertEqual(self.repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(self.repair.agreement_claimant_id, self.claimant.pk)
        self.assertEqual(self.sequence_state(), before)
        self._logger_success(
            "Render rollback",
            "A failed first print or reprint leaves the repair metadata intact",
        )

    def test_concurrent_first_prints_only_reserve_one_number(self) -> None:
        """Simultaneous first prints reserve only one agreement number."""
        self._logger_header("REPAIR AGREEMENT: CONCURRENT FIRST PRINTS")
        url = agreement_url(self.repair)
        barrier = Barrier(2)
        sequence = self.sequence_state()

        def run_print() -> tuple[int, str]:
            """Send one print request from an independent database connection."""
            try:
                client = APIClient()
                client.force_authenticate(get_user_model().objects.get(pk=self.user.pk))
                barrier.wait(timeout=10)
                response = client.post(url, self.payload, format="json")
                return response.status_code, response.headers.get(
                    "Content-Disposition", ""
                )
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(run_print)
            second = executor.submit(run_print)
            first_result, second_result = first.result(timeout=30), second.result(
                timeout=30
            )
        self.assertEqual(first_result[0], 200)
        self.assertEqual(first_result, second_result)
        self.repair.refresh_from_db()
        self.assertEqual(self.repair.agreement_number, sequence[0] + int(sequence[1]))
        self.assertEqual(self.sequence_state(), (self.repair.agreement_number, True))
        self._logger_success(
            "Concurrent first prints",
            "Simultaneous first prints reserve only one agreement number",
        )

    def test_printing_after_deletion_uses_a_new_number(self) -> None:
        """Deleting a repair leaves its agreement number consumed."""
        self._logger_header("REPAIR AGREEMENT: NUMBER AFTER DELETION")
        initial = self.print_agreement(self.repair)
        self.repair.delete()
        self.assertGreater(self.print_agreement(make_repair()), initial)
        self._logger_success(
            "Number after deletion",
            "Deleting a repair leaves its agreement number consumed",
        )
