"""Pagination shared by repair and additional service request lists."""

from rest_framework.pagination import PageNumberPagination


class RequestListPagination(PageNumberPagination):
    """Allow clients to select the page size while bounding each response."""

    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100
