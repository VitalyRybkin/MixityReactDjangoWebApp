from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.views import APIView


class AdditionalServicesExportPermission(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.has_perm(
                "additional_services.export_additionalservicerequest"
            )
        )


class AdditionalServiceCarrierOptionsPermission(BasePermission):
    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and (
                user.has_perm("additional_services.view_additionalservicerequest")
                or user.has_perm("additional_services.add_additionalservicerequest")
            )
        )


class TransportServiceCatalogPermission(BasePermission):
    """Use Additional Services request permissions for the transport catalog."""

    def has_permission(self, request: Request, view: APIView) -> bool:
        user = request.user
        if not user or not user.is_authenticated:
            return False

        method = request.method
        if method is None:
            return False

        permission_by_method = {
            "GET": "view_additionalservicerequest",
            "HEAD": "view_additionalservicerequest",
            "OPTIONS": "view_additionalservicerequest",
            "POST": "add_additionalservicerequest",
        }
        code = permission_by_method.get(method)
        return bool(code and user.has_perm(f"additional_services.{code}"))
