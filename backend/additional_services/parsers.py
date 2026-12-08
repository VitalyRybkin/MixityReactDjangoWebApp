"""Preserve numeric precision when parsing transport request payloads."""

import codecs
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import IO, Any, cast

from django.conf import settings
from rest_framework.exceptions import ParseError
from rest_framework.parsers import BaseParser, JSONParser
from rest_framework.settings import api_settings
from rest_framework.utils import json


class AdditionalServiceJSONParser(JSONParser):
    def parse(
        self,
        stream: IO[Any],
        media_type: str | None = None,
        parser_context: Mapping[str, Any] | None = None,
    ) -> Any:
        encoding = (parser_context or {}).get("encoding", settings.DEFAULT_CHARSET)
        try:
            return json.loads(
                codecs.getreader(encoding)(stream).read(),
                parse_float=Decimal,
                parse_constant=json.strict_constant if self.strict else None,
            )
        except (ValueError, InvalidOperation) as error:
            raise ParseError(f"JSON parse error - {error}") from error


# DRF resolves parser import paths to classes when API settings are accessed.
REQUEST_PARSERS = [
    AdditionalServiceJSONParser if parser is JSONParser else parser
    for parser in cast(Sequence[type[BaseParser]], api_settings.DEFAULT_PARSER_CLASSES)
]
