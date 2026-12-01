"""Characters PostgreSQL cannot store (NUL, and unpaired UTF-16 surrogates) are refused with a
400 before any view runs, instead of failing in the database with a 500.

- RejectUnstorableInput (middleware): the path and the query string, for every request.
- StrictJSONParser (DRF's default JSON parser): every key and text value of a JSON body.
"""
from __future__ import annotations

import re

from django.http import JsonResponse
from rest_framework.exceptions import ParseError
from rest_framework.parsers import JSONParser

UNSTORABLE = re.compile("[\x00\ud800-\udfff]")
MESSAGE = "The request contains a character that cannot be stored (NUL or an unpaired surrogate). Remove it and send again."


def _texts(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


class RejectUnstorableInput:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        query = (text for key, values in request.GET.lists() for text in (key, *values))
        if UNSTORABLE.search(request.path) or any(UNSTORABLE.search(text) for text in query):
            return JsonResponse({"detail": MESSAGE}, status=400)
        return self.get_response(request)


class StrictJSONParser(JSONParser):
    def parse(self, stream, media_type=None, parser_context=None):
        data = super().parse(stream, media_type, parser_context)
        if any(UNSTORABLE.search(text) for text in _texts(data)):
            raise ParseError(MESSAGE)
        return data
