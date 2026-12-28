"""Private seals shared by document generators."""

import re
from io import BytesIO

from django.conf import settings
from PIL import Image
from rest_framework.exceptions import ValidationError


def has_mishenkin_seal(signer_name: str) -> bool:
    return bool(re.search(r"\bМишенькин\b", signer_name, re.IGNORECASE))


def read_mishenkin_seal() -> bytes:
    try:
        seal = (settings.SEALS_DIR / "mishenkin.png").read_bytes()
        with Image.open(BytesIO(seal), formats=["PNG"]) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError(
            {"with_seal": "Файл печати mishenkin.png отсутствует или повреждён."}
        ) from exc
    return seal
