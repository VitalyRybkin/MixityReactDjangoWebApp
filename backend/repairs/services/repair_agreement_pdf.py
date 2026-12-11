from __future__ import annotations

import re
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
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    Flowable,
    Image,
    KeepTogether,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

if TYPE_CHECKING:
    from order.models import Client, Customer
    from repairs.services.repair_agreement import AgreementData, AgreementLine

TITLE = "Соглашение о возмещении расходов на ремонт оборудования"
FONT = "RepairAgreementSerif"
FONT_BOLD = "RepairAgreementSerifBold"
FONT_DIR = Path(__file__).resolve().parents[1] / "fonts"
SIGNATURE_LINE = "_" * 24
_font_lock = Lock()

REQUISITES = (
    ("Юридический адрес:", "legal_address"),
    ("Почтовый адрес:", "address"),
    ("ИНН", "inn"),
    ("КПП", "kpp"),
    ("ОГРН", "ogrn"),
    ("Телефон:", "phone"),
    ("Электронная почта:", "email"),
)
BANK_REQUISITES = (
    ("Наименование банка:", "bank_name"),
    ("БИК", "bank_bik"),
    ("Расчётный счёт:", "bank_account"),
    ("Кор. счёт:", "correspondent_account"),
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


# Use genitive forms only for well-known job titles and unambiguous full names.
# For other cases, preserve the entered name without inventing a declension.
_POSITION_GENITIVE = {
    "генеральный директор": "Генерального директора",
    "директор": "Директора",
    "исполнительный директор": "Исполнительного директора",
    "коммерческий директор": "Коммерческого директора",
    "управляющий директор": "Управляющего директора",
    "директор по развитию": "Директора по развитию",
    "председатель правления": "Председателя правления",
    "индивидуальный предприниматель": "Индивидуального предпринимателя",
}


def _short_signer_genitive(full_name: str) -> tuple[str, str] | None:
    parts = full_name.strip().split()
    if len(parts) != 3 or not all(re.fullmatch(r"[А-Яа-яЁё-]+", p) for p in parts):
        return None

    surname, first, patronymic = parts
    pat = patronymic.lower()
    if pat.endswith(("ович", "евич", "ич")):
        gender = "male"
    elif pat.endswith(("овна", "евна", "ична")):
        gender = "female"
    else:
        return None

    lower = surname.lower()
    if gender == "male":
        if lower.endswith(("ский", "цкий")):
            surname = surname[:-2] + "ого"
        elif lower.endswith(("ов", "ев", "ёв", "ин", "ын")):
            surname += "а"
        elif re.search(r"[бвгджзклмнпрстфхцчшщ]$", lower):
            surname += "а"
        elif lower.endswith("ь"):
            surname = surname[:-1] + "я"
        else:
            return None
    else:
        if lower.endswith(("ова", "ева", "ёва", "ина", "ына")):
            surname = surname[:-1] + "ой"
        elif lower.endswith(("ская", "цкая", "ая")):
            surname = surname[:-2] + "ой"
        elif re.search(r"[бвгджзклмнпрстфхцчшщ]$", lower):
            # Female consonant-ending surnames usually remain unchanged.
            pass
        else:
            return None

    agreement = "действующего" if gender == "male" else "действующей"
    return f"{surname} {first[0]}.{patronymic[0]}.", agreement


def _authority_clause(authority: str) -> str:
    authority = authority.strip()
    if not authority:
        return ""
    first, separator, rest = authority.partition(" ")
    forms = {
        "устав": "Устава",
        "устава": "Устава",
        "доверенность": "доверенности",
        "доверенности": "доверенности",
        "приказ": "приказа",
        "приказа": "приказа",
        "решение": "решения",
        "решения": "решения",
    }
    genitive = forms.get(first.casefold())
    if genitive:
        return f"на основании {genitive}{separator}{rest}"
    # Unknown document titles retain their original wording.
    return f"на основании документа «{authority}»"


def _party_intro(party: Client | Customer, role: str) -> str:
    organization = re.sub(r'"([^"\n]+)"', r"«\1»", (party.organization or "").strip())
    lead = f"{organization}, именуемое в дальнейшем «{role}»"
    full_name = party.signer_name.strip()
    position = party.signer_position.strip()
    authority = _authority_clause(party.signer_authority)
    name = _short_signer_genitive(full_name)
    genitive_position = _POSITION_GENITIVE.get(" ".join(position.casefold().split()))
    if name and (not position or genitive_position):
        signer, agreement = name
        title = f"{genitive_position} " if genitive_position else ""
        intro = f"{lead}, в лице {title}{signer}"
        return f"{intro}, {agreement} {authority}" if authority else intro

    # Keep one contractual construction for every signer. An incomplete or
    # unfamiliar name stays as entered; never switch to a different preamble.
    title = genitive_position or position
    intro = f"{lead}, в лице {title + ' ' if title else ''}{full_name}"
    agreement = name[1] if name else "действующего"
    return f"{intro}, {agreement} {authority}" if authority else intro


def _specification_table(
    lines: list[AgreementLine],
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
                "Наименование",
                "Кол-во",
                "Цена за ед., руб.",
                "Сумма, руб.",
            )
        ]
    ]
    number_widths = [57.0, 78.0, 99.0]
    for index, line in enumerate(lines, start=1):
        description = escape(" ".join(line.description.split()))
        name = escape(" ".join(line.name.split()))
        if description:
            name = f"<b>{name}</b><br/>{description}"
        values = (
            _money(line.quantity),
            "-" if line.unit_price is None else _money(line.unit_price),
            _money(line.amount),
        )
        for column, value in enumerate(values):
            number_widths[column] = max(
                number_widths[column],
                pdfmetrics.stringWidth(value, number.fontName, number.fontSize) + 13,
            )
        rows.append(
            [
                _paragraph(str(index), number),
                Paragraph(name, body),
                *[_paragraph(value, number) for value in values],
            ]
        )
    table = LongTable(
        rows,
        colWidths=[26, width - 26 - sum(number_widths), *number_widths],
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


class _SealedSignature(Flowable):
    def __init__(self, signature: Paragraph, seal: bytes) -> None:
        super().__init__()
        self.signature = signature
        # The outer ring of mishenkin.png spans 103 of the 150 image pixels.
        image_width = 40 * mm * 150 / 103
        self.seal = Image(
            BytesIO(seal), width=image_width, height=image_width, kind="bound"
        )
        line_width = pdfmetrics.stringWidth(
            SIGNATURE_LINE, signature.style.fontName, signature.style.fontSize
        )
        # Keep the right edge of the ring inside the printed signature line.
        self.seal_x = line_width - self.seal.drawWidth * 124 / 150 - 3
        self.underline_depth = signature.style.fontSize + 1.5
        # The handwritten signature ends near 73% of the way down this PNG.
        height_above_underline = self.seal.drawHeight * 0.73
        self.height_below_underline = self.seal.drawHeight - height_above_underline
        # The PNG's blank top margin can extend into the padding below the title.
        self.top_padding = max(
            0,
            height_above_underline - self.underline_depth - self.seal.drawHeight * 0.14,
        )

    def wrap(self, availWidth: float, availHeight: float) -> tuple[float, float]:
        self.width, signature_height = self.signature.wrap(availWidth, availHeight)
        self.bottom_padding = max(
            0, self.underline_depth + self.height_below_underline - signature_height
        )
        self.height = signature_height + self.bottom_padding
        return self.width, self.height

    def draw(self) -> None:
        self.signature.drawOn(self.canv, 0, self.bottom_padding)
        underline_y = self.height - self.underline_depth
        self.seal.drawOn(
            self.canv, self.seal_x, underline_y - self.height_below_underline
        )


def _signature_table(
    data: AgreementData,
    width: float,
    body: ParagraphStyle,
    heading: ParagraphStyle,
    seal: bytes | None,
) -> Table:
    parties = (data.claimant, data.customer)
    position_style = ParagraphStyle("AgreementSignerPosition", parent=body, leading=11)
    positions = [
        (
            [_paragraph(party.signer_position, position_style)]
            if party.signer_position.strip()
            else []
        )
        for party in parties
    ]
    has_positions = any(positions)
    claimant_paragraph = _paragraph(
        f"{SIGNATURE_LINE} / {data.claimant.signer_name} /", body
    )
    customer_signature = _paragraph(
        f"{SIGNATURE_LINE} / {data.customer.signer_name} /", body
    )
    claimant_signature: Flowable = claimant_paragraph
    claimant_width = width * 3 / 5
    position_padding = 16.0 if has_positions else 0.0
    signature_padding = 0.0 if has_positions else 16.0
    if seal is not None:
        sealed_signature = _SealedSignature(claimant_paragraph, seal)
        claimant_signature = sealed_signature
        seal_padding = sealed_signature.top_padding
        if has_positions:
            signature_padding = max(0, seal_padding - 2 * body.leading) * (2 / 3)
            # Keep the seal clear of the requisites as it overlaps the title row.
            position_padding = max(
                position_padding,
                seal_padding - position_style.leading - signature_padding + 6,
            )
        else:
            signature_padding += seal_padding
    return Table(
        [
            [
                _party_details(data.claimant, "Потерпевший", body, heading),
                _party_details(data.customer, "Ответственное лицо", body, heading),
            ],
            positions,
            [claimant_signature, customer_signature],
        ],
        colWidths=[claimant_width, width - claimant_width],
        style=TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 1), (-1, 1), position_padding),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 0),
                ("TOPPADDING", (0, 2), (-1, 2), signature_padding),
                ("NOSPLIT", (0, 1), (-1, 2)),
            ]
        ),
        hAlign="LEFT",
    )


def _page_number(canvas: Canvas, doc: SimpleDocTemplate) -> None:
    canvas.saveState()
    canvas.setFont(FONT, 8)
    canvas.drawRightString(A4[0] - doc.rightMargin, 15, f"Страница {doc.page}")
    canvas.restoreState()


def render_agreement_pdf(
    data: AgreementData, agreement_number: int, *, seal: bytes | None = None
) -> bytes:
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

    contract = data.contract
    story: list[Flowable] = [
        _paragraph(f"{TITLE} № {agreement_number}", title),
        _paragraph(f"{data.date:%d.%m.%Y}", date_style),
        _paragraph(
            f"{_party_intro(data.claimant, 'Потерпевший')}, и "
            f"{_party_intro(data.customer, 'Ответственное лицо')}, "
            "вместе именуемые «Стороны», а по отдельности «Сторона», "
            "заключили настоящее Соглашение о нижеследующем:",
            body,
        ),
        _paragraph("1. ПРЕДМЕТ СОГЛАШЕНИЯ", heading),
        _paragraph(
            "1.1. Настоящее Соглашение заключено на основании ст. 1064 Гражданского кодекса Российской Федерации "
            "и акта осмотра строительного оборудования и принадлежностей для пневмотранспортной установки, "
            "переданного «Ответственному лицу»"
            + (" по:" if contract is not None else "."),
            body,
        ),
    ]
    if contract is not None:
        story.append(
            _paragraph(
                f"Договор аренды оборудования №{contract.contract_number} "
                f"от {contract.contract_date:%d.%m.%Y}.",
                body,
            )
        )
    if data.construction_object is not None:
        construction = data.construction_object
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
        ]
    )
    for category, label in (
        ("service", "Выполненные работы:"),
        ("part", "Запасные части:"),
    ):
        lines = [line for line in data.lines if line.category == category]
        if lines:
            story.extend(
                [
                    _paragraph(label, heading),
                    _specification_table(lines, width, cell, cell_head, number),
                ]
            )

    if any(line.unit_price is None for line in data.lines):
        story.append(
            _paragraph(
                "Если цена за единицу не указана, возмещение установлено за всю позицию.",
                ParagraphStyle("AgreementTableNote", parent=body, spaceBefore=4),
            )
        )

    rubles, kopecks = f"{data.total:,.2f}".replace(",", " ").split(".")
    words = num2words(
        data.total, lang="ru", to="currency", currency="RUB", cents=False, separator=""
    ).capitalize()
    story.extend(
        [
            Paragraph(f"<b>Итого к возмещению: {_money(data.total)} руб.</b>", heading),
            _paragraph("2. УСЛОВИЯ ВОЗМЕЩЕНИЯ УЩЕРБА", heading),
            _paragraph(
                "2.1. «Ответственное лицо» возмещает «Потерпевшему» ущерб "
                f"в сумме {rubles} руб. {kopecks} коп. ({words}) (Без НДС) путём "
                "перечисления денежных средств на расчётный счёт «Потерпевшего».",
                body,
            ),
            _paragraph(
                "2.2. Обязательства по возмещению ущерба считаются исполненными с момента "
                "зачисления денежных средств на расчётный счёт «Потерпевшего».",
                body,
            ),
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
                    _signature_table(data, width, details, heading, seal),
                ]
            ),
        ]
    )
    doc.build(story, onFirstPage=_page_number, onLaterPages=_page_number)
    return buffer.getvalue()
