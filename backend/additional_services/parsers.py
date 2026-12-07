"""Preserve numeric precision when parsing transport request payloads."""

import codecs
from decimal import Decimal, InvalidOperation
from typing import Any, BinaryIO

from django.conf import settings
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser
from rest_framework.settings import api_settings
from rest_framework.utils import json


class AdditionalServiceJSONParser(JSONParser):
    def parse(
        self,
        stream: BinaryIO,
        media_type: str | None = None,
        parser_context: dict[str, Any] | None = None,
    ) -> Any:
        encoding = (parser_context or {}).get("encoding", settings.DEFAULT_CHARSET)
        try:
            return json.load(
                codecs.getreader(encoding)(stream),
                parse_float=Decimal,
                parse_constant=json.strict_constant if self.strict else None,
            )
        except (ValueError, InvalidOperation) as error:
            raise ParseError(f"JSON parse error - {error}") from error


REQUEST_PARSERS = [
    AdditionalServiceJSONParser if parser is JSONParser else parser
    for parser in api_settings.DEFAULT_PARSER_CLASSES
]
