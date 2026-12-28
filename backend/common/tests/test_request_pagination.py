"""Check the pagination contract for repair and additional service lists."""

from django.test import SimpleTestCase
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from common.pagination import RequestListPagination


class TestRequestListPagination(SimpleTestCase):
    def test_sizes_and_offsets(self) -> None:
        for size in (10, 25, 50):
            with self.subTest(size=size):
                request = Request(
                    APIRequestFactory().get("/", {"page": 2, "page_size": size})
                )
                paginator = RequestListPagination()
                # Django accepts sequences, but DRF stubs require a QuerySet.
                rows = paginator.paginate_queryset(
                    range(101), request  # type: ignore[arg-type]
                )
                self.assertEqual(rows, list(range(size, size * 2)))
                response = paginator.get_paginated_response(rows)
                self.assertEqual(response.data["count"], 101)
                self.assertIn(f"page_size={size}", response.data["next"])

    def test_defaults_and_limit(self) -> None:
        for params, expected in (
            ({}, 10),
            ({"page_size": 0}, 10),
            ({"page_size": "invalid"}, 10),
            ({"page_size": 200}, 100),
        ):
            with self.subTest(params=params):
                request = Request(APIRequestFactory().get("/", params))
                self.assertEqual(
                    RequestListPagination().get_page_size(request), expected
                )
