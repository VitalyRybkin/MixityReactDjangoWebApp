import posixpath
from pathlib import Path

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.http import Http404, HttpRequest
from django.http.response import HttpResponseBase
from django.urls import include, path
from django.views.generic import RedirectView
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenRefreshView

from common.views import doc_page, UserMeView
from core.api.auth import LoginTokenObtainPairView
from core.api.health import health_check


def serve_public_media(
    request: HttpRequest, path: str, document_root: str | Path
) -> HttpResponseBase:
    """Keep private documents out of development media serving."""
    normalized = posixpath.normpath(path).lstrip("/")
    if normalized.split("/", 1)[0].casefold() in {"docs", "repair_closing"}:
        raise Http404
    return serve(request, path, document_root=str(document_root))


urlpatterns = [
    path("admin/", admin.site.urls),

    # Health
    path("api/health/", health_check, name="health-check"),

    # Authentication
    path(
        "api/auth/token/",
        LoginTokenObtainPairView.as_view(),
        name="token_obtain_pair",
    ),
    path(
        "api/auth/token/refresh/",
        TokenRefreshView.as_view(),
        name="token_refresh",
    ),
    path("api/auth/user/me/", UserMeView.as_view(), name="current_user", ),

    # API
    path("api/logistic/", include("logistic.urls")),
    path("api/catalog/", include("catalog.api.urls")),
    path("api/stocks/", include("stock.urls")),
    path("api/contacts/", include("contacts.urls")),
    path("api/notifications/", include("notifications.urls")),
    path("api/common/", include("common.urls")),
    path("api/orders/", include("order.urls.clients")),
    path("api/orders/", include("order.urls.customers")),
    path("api/orders/", include("order.urls.orders")),
    path("api/repair/", include("repairs.urls")),
    path("api/additional_services/", include("additional_services.urls")),
]


if settings.DEBUG:
    urlpatterns += [
        path(
            "",
            RedirectView.as_view(
                url="/api-docs/",
                permanent=False,
            ),
            name="development-home",
        ),
        path("api-docs/", doc_page, name="docs-home"),

        path("api/auth/", include("rest_framework.urls")),

        path(
            "api/schema/",
            SpectacularAPIView.as_view(
                permission_classes=[AllowAny],
            ),
            name="schema",
        ),
        path(
            "docs/",
            SpectacularSwaggerView.as_view(
                url_name="schema",
                permission_classes=[AllowAny],
            ),
            name="swagger-ui",
        ),

        # Authentication OpenAPI
        path(
            "api/schema/auth/",
            SpectacularAPIView.as_view(
                urlconf="common.schema_auth_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-auth",
        ),
        path(
            "api/docs/auth/",
            SpectacularSwaggerView.as_view(
                url_name="schema-auth",
                permission_classes=[AllowAny],
            ),
            name="swagger-auth",
        ),

        # Catalog OpenAPI
        path(
            "api/schema/catalog/",
            SpectacularAPIView.as_view(
                urlconf="catalog.api.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-catalog",
        ),
        path(
            "api/docs/catalog/",
            SpectacularSwaggerView.as_view(
                url_name="schema-catalog",
                permission_classes=[AllowAny],
            ),
            name="swagger-catalog",
        ),

        # Logistic OpenAPI
        path(
            "api/schema/logistic/",
            SpectacularAPIView.as_view(
                urlconf="logistic.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-logistic",
        ),
        path(
            "api/docs/logistic/",
            SpectacularSwaggerView.as_view(
                url_name="schema-logistic",
                permission_classes=[AllowAny],
            ),
            name="swagger-logistic",
        ),

        # Stock OpenAPI
        path(
            "api/schema/stock/",
            SpectacularAPIView.as_view(
                urlconf="stock.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-stock",
        ),
        path(
            "api/docs/stock/",
            SpectacularSwaggerView.as_view(
                url_name="schema-stock",
                permission_classes=[AllowAny],
            ),
            name="swagger-stock",
        ),

        # Contacts OpenAPI
        path(
            "api/schema/contacts/",
            SpectacularAPIView.as_view(
                urlconf="contacts.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-contacts",
        ),
        path(
            "api/docs/contacts/",
            SpectacularSwaggerView.as_view(
                url_name="schema-contacts",
                permission_classes=[AllowAny],
            ),
            name="swagger-contacts",
        ),

        # Notifications OpenAPI
        path(
            "api/schema/notifications/",
            SpectacularAPIView.as_view(
                urlconf="notifications.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-notifications",
        ),
        path(
            "api/docs/notifications/",
            SpectacularSwaggerView.as_view(
                url_name="schema-notifications",
                permission_classes=[AllowAny],
            ),
            name="swagger-notifications",
        ),

        # Common OpenAPI
        path(
            "api/schema/common/",
            SpectacularAPIView.as_view(
                urlconf="common.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-common",
        ),
        path(
            "api/docs/common/",
            SpectacularSwaggerView.as_view(
                url_name="schema-common",
                permission_classes=[AllowAny],
            ),
            name="swagger-common",
        ),

        # Client OpenAPI
        path(
            "api/schema/client/",
            SpectacularAPIView.as_view(
                urlconf="order.schema_clients_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-client",
        ),
        path(
            "api/docs/client/",
            SpectacularSwaggerView.as_view(
                url_name="schema-client",
                permission_classes=[AllowAny],
            ),
            name="swagger-client",
        ),

        # Customer OpenAPI
        path(
            "api/schema/customer/",
            SpectacularAPIView.as_view(
                urlconf="order.schema_customers_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-customer",
        ),
        path(
            "api/docs/customer/",
            SpectacularSwaggerView.as_view(
                url_name="schema-customer",
                permission_classes=[AllowAny],
            ),
            name="swagger-customer",
        ),

        # Order OpenAPI
        path(
            "api/schema/order/",
            SpectacularAPIView.as_view(
                urlconf="order.schema_orders_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-order",
        ),
        path(
            "api/docs/order/",
            SpectacularSwaggerView.as_view(
                url_name="schema-order",
                permission_classes=[AllowAny],
            ),
            name="swagger-order",
        ),

        # Repair OpenAPI
        path(
            "api/schema/repair/",
            SpectacularAPIView.as_view(
                urlconf="repairs.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-repair",
        ),
        path(
            "api/docs/repair/",
            SpectacularSwaggerView.as_view(
                url_name="schema-repair",
                permission_classes=[AllowAny],
            ),
            name="swagger-repair",
        ),

        # Additional services OpenAPI
        path(
            "api/schema/additional_services/",
            SpectacularAPIView.as_view(
                urlconf="additional_services.schema_urls",
                permission_classes=[AllowAny],
            ),
            name="schema-additional-services",
        ),
        path(
            "api/docs/additional_services/",
            SpectacularSwaggerView.as_view(
                url_name="schema-additional-services",
                permission_classes=[AllowAny],
            ),
            name="swagger-additional-services",
        ),
    ]

    urlpatterns += [
        path("", include("catalog.web.urls")),
    ]

    if settings.DEBUG:
        urlpatterns += static(
            settings.MEDIA_URL,
            view=serve_public_media,
            document_root=settings.MEDIA_ROOT,
        )
