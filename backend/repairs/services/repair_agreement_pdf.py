from __future__ import annotations

from decimal import Decimal
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

from num2words import num2words
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    KeepTogether,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

if TYPE_CHECKING:
    from order.models import Client, Customer
    from repairs.services.repair_agreement import AgreementData

TITLE = "Соглашение о возмещении расходов на ремонт оборудования"
FONT = "RepairAgreementSerif"
FONT_BOLD = "RepairAgreementSerifBold"
FONT_DIR = Path(__file__).resolve().parents[1] / "fonts"
_font_lock = Lock()

REQUISITES = (
    ("Юридический адрес", "legal_address"),
    ("Адрес для связи", "address"),
    ("ИНН", "inn"),
    ("КПП", "kpp"),
    ("ОГРН", "ogrn"),
    ("Телефон", "phone"),
    ("Электронная почта", "email"),
)
BANK_REQUISITES = (
    ("Наименование банка", "bank_name"),
    ("БИК", "bank_bik"),
    ("Расчётный счёт", "bank_account"),
    ("Корреспондентский счёт", "correspondent_account"),
)


def _register_fonts() -> None:
    with _font_lock:
        if FONT_BOLD not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(FONT, str(FONT_DIR / "DejaVuSerif.ttf")))
            pdfmetrics.registerFont(
                TTFont(FONT_BOLD, str(FONT_DIR / "DejaVuSerif-Bold.ttf"))
            )
            pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD)


def _paragraph(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(" ".join(text.split())), style)


def _money(value: Decimal) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


def _party_intro(party: Client | Customer, role: str) -> str:
    representative = [f"ФИО — {party.signer_name.strip()}"]
    position = party.signer_position.strip()
    if position:
        representative.append(f"должность — {position}")
    authority = party.signer_authority.strip()
    if authority:
        representative.append(f"основание полномочий — {authority}")
    return (
        f"{party.organization} (далее — «{role}») в лице представителя "
        f"({', '.join(representative)})"
    )


def _specification_table(
    data: AgreementData,
    width: float,
    body: ParagraphStyle,
    head: ParagraphStyle,
    number: ParagraphStyle,
) -> LongTable:
    rows = [
        [
            _paragraph(label, head)
            for label in (
                "№",
                "Работы и запасные части",
                "Кол-во",
                "Цена за ед., руб.",
                "Сумма, руб.",
            )
        ]
    ]
    for index, line in enumerate(data.lines, start=1):
        description = escape(" ".join(line.description.split()))
        name = escape(" ".join(line.name.split()))
        if description:
            name = f"<b>{name}</b><br/>{description}"
        rows.append(
            [
                _paragraph(str(index), number),
                Paragraph(name, body),
                _paragraph(_money(line.quantity), number),
                _paragraph(_money(line.unit_price), number),
                _paragraph(_money(line.amount), number),
            ]
        )
    rows.append(
        [
            "",
            Paragraph("<b>Итого</b>", body),
            "",
            "",
            Paragraph(f"<b>{_money(data.total)}</b>", number),
        ]
    )
    table = LongTable(
        rows,
        colWidths=[26, width - 260, 57, 78, 99],
        repeatRows=1,
        splitInRow=1,
        hAlign="LEFT",
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#aaaaaa")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def _party_details(
    party: Client | Customer, role: str, body: ParagraphStyle, heading: ParagraphStyle
) -> list[Flowable]:
    cells: list[Flowable] = [
        _paragraph(role, heading),
        _paragraph(party.organization or "", body),
    ]
    for label, field in REQUISITES:
        value = getattr(party, field)
        if value and str(value).strip():
            cells.append(_paragraph(f"{label} {value}", body))
    bank_details = [
        _paragraph(f"{label} {value}", body)
        for label, field in BANK_REQUISITES
        if (value := getattr(party, field).strip())
    ]
    if bank_details:
        cells.append(Paragraph("<b>Банковские реквизиты</b>", body))
        cells.extend(bank_details)
    return cells


def _party_signature(party: Client | Customer, body: ParagraphStyle) -> list[Flowable]:
    signature: list[Flowable] = []
    if party.signer_position.strip():
        signature.append(_paragraph(party.signer_position, body))
    signature.append(_paragraph(f"________________ / {party.signer_name} /", body))
    return signature


def _page_number(canvas: Canvas, doc: SimpleDocTemplate) -> None:
    canvas.saveState()
    canvas.setFont(FONT, 8)
    canvas.drawRightString(A4[0] - doc.rightMargin, 15, f"Страница {doc.page}")
    canvas.restoreState()


def render_agreement_pdf(data: AgreementData, agreement_number: int) -> bytes:
    _register_fonts()
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=f"{TITLE} № {agreement_number}",
        leftMargin=50,
        rightMargin=43,
        topMargin=38,
        bottomMargin=32,
    )
    width = doc.width - 12
    body = ParagraphStyle(
        "AgreementBody", fontName=FONT, fontSize=10.5, leading=14, spaceAfter=6
    )
    title = ParagraphStyle(
        "AgreementTitle",
        parent=body,
        fontName=FONT_BOLD,
        fontSize=14,
        leading=18,
        alignment=TA_CENTER,
        spaceAfter=10,
    )
    heading = ParagraphStyle(
        "AgreementHeading",
        parent=body,
        fontName=FONT_BOLD,
        spaceBefore=8,
        keepWithNext=True,
    )
    date_style = ParagraphStyle("AgreementDate", parent=body, alignment=TA_RIGHT)
    cell = ParagraphStyle(
        "AgreementCell", parent=body, fontSize=8.5, leading=11, spaceAfter=0
    )
    cell_head = ParagraphStyle(
        "AgreementCellHead",
        parent=cell,
        fontName=FONT_BOLD,
        alignment=TA_CENTER,
    )
    number = ParagraphStyle("AgreementNumber", parent=cell, alignment=TA_RIGHT)
    details = ParagraphStyle(
        "AgreementDetails", parent=body, fontSize=9, leading=12, spaceAfter=4
    )

    story: list[Flowable] = [
        _paragraph(f"{TITLE} № {agreement_number}", title),
        _paragraph(f"{data.date:%d.%m.%Y}", date_style),
        _paragraph(
            f"{_party_intro(data.claimant, 'Потерпевший')} и "
            f"{_party_intro(data.customer, 'Ответственное лицо')} "
            "(далее совместно — «Стороны», по отдельности — «Сторона») "
            "заключили настоящее Соглашение о нижеследующем.",
            body,
        ),
        _paragraph("1. ПРЕДМЕТ СОГЛАШЕНИЯ", heading),
        _paragraph(
            "1.1. Настоящее Соглашение заключено в связи с расходами на ремонт оборудования.",
            body,
        ),
    ]
    if data.contract is not None:
        story.append(
            _paragraph(
                f"Договор аренды оборудования № {data.contract.contract_number} "
                f"от {data.contract.contract_date:%d.%m.%Y}.",
                body,
            )
        )
    if data.construction_object is not None:
        construction = data.construction_object
        story.append(
            _paragraph(f"Объект эксплуатации оборудования — {construction.name}.", body)
        )
        if (construction.address or "").strip():
            story.append(
                _paragraph(
                    f"Адрес эксплуатации оборудования — {construction.address}.", body
                )
            )
    story.extend(
        [
            _paragraph(
                "1.2. «Ответственное лицо» обязуется добровольно возместить "
                "«Потерпевшему» расходы на ремонт оборудования.",
                body,
            ),
            _paragraph(
                "1.3. В размер возмещаемых расходов входят следующие работы и запасные части.",
                body,
            ),
            _specification_table(data, width, cell, cell_head, number),
            _paragraph("2. УСЛОВИЯ ВОЗМЕЩЕНИЯ РАСХОДОВ", heading),
        ]
    )
    words = num2words(data.total, lang="ru", to="currency", currency="RUB")
    payment = (
        " путём перечисления денежных средств на расчётный счёт «Потерпевшего»"
        if data.claimant.bank_account.strip()
        else ""
    )
    story.append(
        _paragraph(
            f"2.1. «Ответственное лицо» возмещает «Потерпевшему» расходы "
            f"в сумме {_money(data.total)} руб. ({words}){payment}.",
            body,
        )
    )
    if payment:
        story.append(
            _paragraph(
                "2.2. Обязательство по возмещению расходов считается исполненным "
                "с момента зачисления денежных средств на расчётный счёт «Потерпевшего».",
                body,
            )
        )
    story.extend(
        [
            _paragraph("3. ПРАВА И ОБЯЗАННОСТИ СТОРОН", heading),
            _paragraph(
                "3.1. «Потерпевший» обязуется сохранять конфиденциальность сведений о сумме "
                "возмещения и иной конфиденциальной информации, полученной при заключении Соглашения.",
                body,
            ),
            _paragraph(
                "3.2. «Ответственное лицо» обязуется своевременно и в полном объёме уплатить "
                "сумму возмещения и принимать возможные меры по предотвращению новых случаев "
                "причинения ущерба и уменьшению его последствий.",
                body,
            ),
            _paragraph("4. ВСТУПЛЕНИЕ В СИЛУ И СРОК ДЕЙСТВИЯ", heading),
            _paragraph(
                "4.1. Соглашение вступает в силу с момента заключения и действует "
                "до полного исполнения Сторонами своих обязательств.",
                body,
            ),
            _paragraph("5. ИНЫЕ УСЛОВИЯ", heading),
            _paragraph(
                "5.1. Стороны разрешают споры путём переговоров. При невозможности достичь "
                "соглашения спор передаётся на рассмотрение суда в порядке, предусмотренном "
                "законодательством Российской Федерации.",
                body,
            ),
            _paragraph(
                "5.2. По вопросам, не урегулированным Соглашением, Стороны руководствуются "
                "действующим законодательством.",
                body,
            ),
            _paragraph("5.3. Соглашение составлено в двух экземплярах.", body),
            KeepTogether(
                [
                    _paragraph("6. АДРЕСА, РЕКВИЗИТЫ И ПОДПИСИ СТОРОН", heading),
                    Table(
                        [
                            [
                                _party_details(
                                    data.claimant, "Потерпевший", details, heading
                                ),
                                _party_details(
                                    data.customer,
                                    "Ответственное лицо",
                                    details,
                                    heading,
                                ),
                            ],
                            [
                                _party_signature(data.claimant, details),
                                _party_signature(data.customer, details),
                            ],
                        ],
                        colWidths=[width / 2, width / 2],
                        style=TableStyle(
                            [
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("TOPPADDING", (0, 1), (-1, 1), 8),
                            ]
                        ),
                        hAlign="LEFT",
                    ),
                ]
            ),
        ]
    )
    doc.build(story, onFirstPage=_page_number, onLaterPages=_page_number)
    return buffer.getvalue()
