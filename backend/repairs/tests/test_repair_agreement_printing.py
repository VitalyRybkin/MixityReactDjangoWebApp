from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from io import BytesIO
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection, connections
from django.test import SimpleTestCase
from django.urls import reverse
from drf_spectacular.generators import SchemaGenerator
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
from repairs.models.repair_request import (
    RepairPart,
    RepairRequest,
    RepairService,
    RepairSpecification,
)
from repairs.routes import RepairRequestRoutes
from repairs.services.repair_agreement import _agreement_data
from repairs.services.repair_agreement_pdf import TITLE, render_agreement_pdf

AGREEMENT_DATE = date(2026, 12, 2)


def agreement_url(repair: RepairRequest) -> str:
    return reverse(
        f"repairs:{RepairRequestRoutes.PRINT_AGREEMENT.name}", kwargs={"pk": repair.pk}
    )


def make_claimant() -> Client:
    return ClientFactory.create(
        organization="ООО «Потерпевший»",
        signer_name="Петров Пётр Петрович",
        bank_account="01234567890123456789",
        signer_authority="Устав",
        legal_address="Юридический адрес потерпевшего",
    )


def make_repair(location: str = "site") -> RepairRequest:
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
    )
    RepairSpecification.objects.create(
        repair_request=repair,
        part=part,
        quantity=Decimal("2.50"),
        price_per_item=Decimal("1.33"),
        is_rebillable=True,
    )
    RepairSpecification.objects.create(
        repair_request=repair,
        part=excluded,
        quantity=1,
        price_per_item=999,
    )
    return repair


def pdf_text(pdf: bytes) -> str:
    return " ".join(
        text
        for page in PdfReader(BytesIO(pdf)).pages
        for text in page.extract_text().split()
    )


class TestRepairAgreementAPI(TestLoggerMixin, APITestCase):
    def setUp(self) -> None:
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
        self.repair.refresh_from_db()
        self.assertIsNone(self.repair.agreement_number)
        self.assertIsNone(self.repair.agreement_date)
        self.assertIsNone(self.repair.agreement_claimant_id)

    def test_denies_unauthenticated_and_ordinary_crud_users(self) -> None:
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

    def test_get_is_not_a_preview_and_unknown_repair_returns_404(self) -> None:
        self.assertEqual(self.client.get(self.url).status_code, 405)
        missing = reverse(
            f"repairs:{RepairRequestRoutes.PRINT_AGREEMENT.name}", kwargs={"pk": 999999}
        )
        self.assertEqual(
            self.client.post(missing, self.payload, format="json").status_code, 404
        )
        self.assert_metadata_is_empty()

    def test_rejects_missing_invalid_and_new_archived_claimants_and_invalid_dates(
        self,
    ) -> None:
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

    def test_rejects_repairs_without_rebillable_lines(self) -> None:
        self.repair.specifications.update(is_rebillable=False)
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("specifications", response.data["errors"])
        self.assert_metadata_is_empty()

    def test_rejects_invalid_monetary_values(self) -> None:
        for quantity, price in ((0, 10), (1, -1), (1, None), (1, 0)):
            with self.subTest(quantity=quantity, price=price):
                self.repair.specifications.filter(is_rebillable=True).update(
                    quantity=quantity, price_per_item=price
                )
                response = self.client.post(self.url, self.payload, format="json")
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn("specifications", response.data["errors"])
        self.assert_metadata_is_empty()

    def test_rejects_missing_or_inconsistent_responsible_customer(self) -> None:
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

    def test_rejects_missing_required_document_identity(self) -> None:
        self.claimant.signer_name = ""
        self.claimant.save(update_fields=["signer_name"])
        response = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("agreement_claimant", response.data["errors"])
        self.assert_metadata_is_empty()

    def test_legacy_repair_resolves_customer_from_either_existing_relation(
        self,
    ) -> None:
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

    def test_pdf_contents_rounding_cyrillic_and_optional_requisites(self) -> None:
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
            "в лице представителя (ФИО — Петров Пётр Петрович, основание полномочий — Устав)",
            "ООО «Ответственное лицо»",
            "ФИО — Иванов Иван Иванович, должность — Генеральный директор",
            "по отдельности — «Сторона»",
            "АР-42 от 15.01.2026",
            "Строительный объект",
            "Адрес эксплуатации",
            "Замена муфты",
            "Проверка <узла> & сборка",
            "Хомут силовой",
            "1,50",
            "2,45",
            "3,68",
            "3,33",
            "7,01",
            "семь рублей, одна копейка",
            "путём перечисления денежных средств на расчётный счёт «Потерпевшего»",
            "2.2. Обязательство по возмещению расходов считается исполненным",
            "Юридический адрес потерпевшего",
            "Банковские реквизиты",
            "01234567890123456789",
        ):
            with self.subTest(text=value):
                self.assertIn(value, text)
        self.assertNotIn("Неперевыставляемая позиция", text)
        self.assertNotIn("Наименование банка", text)
        self.assertNotIn("БИК", text)

    def test_pdf_omits_unspecified_authority_and_payment_details(self) -> None:
        self.claimant.signer_authority = ""
        self.claimant.bank_account = ""
        self.claimant.save(update_fields=["signer_authority", "bank_account"])
        data = _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk)
        document = pdf_text(render_agreement_pdf(data, 42))

        self.assertIn("в лице представителя (ФИО — Петров Пётр Петрович)", document)
        self.assertIn("2.1. «Ответственное лицо» возмещает", document)
        for text in (
            "основание полномочий",
            "2.2.",
            "Банковские реквизиты",
            "Без НДС",
            "акта осмотра",
        ):
            self.assertNotIn(text, document)

    def test_long_descriptions_and_repeated_table_headers(self) -> None:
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
                )
                for _ in range(60)
            ]
        )
        document = render_agreement_pdf(
            _agreement_data(self.repair, AGREEMENT_DATE, self.claimant.pk), 42
        )
        pages = PdfReader(BytesIO(document)).pages
        self.assertGreaterEqual(len(pages), 4)
        self.assertGreater(
            sum("Работы и запасные части" in page.extract_text() for page in pages), 1
        )
        self.assertEqual(pdf_text(document).count("Хомут силовой"), 61)
        self.assertIn("Конец длинного описания.", pdf_text(document))
        self.assertIn("ПОДПИСИ СТОРОН", pages[-1].extract_text())


class TestRepairAgreementOpenAPI(SimpleTestCase):
    def test_documents_pdf_and_error_responses(self) -> None:
        schema = SchemaGenerator().get_schema(public=True)
        assert schema is not None
        path = next(path for path in schema["paths"] if path.endswith("/agreement/"))
        operation = schema["paths"][path]["post"]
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


@skipUnless(
    connection.vendor == "postgresql",
    "Requires PostgreSQL agreement sequence and row locks",
)
class TestPostgresRepairAgreementPrinting(TestLoggerMixin, APITransactionTestCase):
    def setUp(self) -> None:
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
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT last_value, is_called FROM repairs_agreement_number_seq"
            )
            return cursor.fetchone()

    def print_agreement(self, repair: RepairRequest, *expected_text: str) -> int:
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
        self.assertEqual(
            response["Content-Disposition"],
            f'attachment; filename="repair-agreement-{number}.pdf"',
        )
        text = pdf_text(response.content)
        for value in (TITLE, f"№ {number}", *expected_text):
            self.assertIn(value, text)
        return number

    def test_first_and_repeated_prints_use_one_number_and_save_changes(self) -> None:
        self._logger_header("REPAIR AGREEMENT: ISSUE AND REPRINT")
        initial = self.print_agreement(self.repair)
        self.assertEqual(self.repair.agreement_date, AGREEMENT_DATE)
        self.assertEqual(self.repair.agreement_claimant_id, self.claimant.pk)
        sequence = self.sequence_state()
        replacement = ClientFactory.create(
            organization="ООО «Новый потерпевший»", signer_name="Новый Подписант"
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

    def test_workshop_and_archived_saved_claimant_can_be_printed(self) -> None:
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

    def test_removing_rebillable_lines_blocks_pdf_without_clearing_metadata(
        self,
    ) -> None:
        number = self.print_agreement(self.repair)
        sequence = self.sequence_state()
        self.repair.specifications.update(is_rebillable=False)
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

    def test_pdf_failure_keeps_first_and_repeated_generation_atomic(self) -> None:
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
            organization="Другой потерпевший", signer_name="Новый Подписант"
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

    def test_concurrent_first_prints_only_reserve_one_number(self) -> None:
        self._logger_header("REPAIR AGREEMENT: CONCURRENT FIRST PRINTS")
        url = agreement_url(self.repair)
        barrier = Barrier(2)
        sequence = self.sequence_state()

        def run_print() -> tuple[int, str]:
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

    def test_printing_after_deletion_uses_a_new_number(self) -> None:
        initial = self.print_agreement(self.repair)
        self.repair.delete()
        self.assertGreater(self.print_agreement(make_repair()), initial)
