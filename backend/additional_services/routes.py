from core.api.routing import ApiRoute


class AdditionalServicesRoutes:
    LIST_CREATE = ApiRoute("", "additional_services_list_create")
    CARRIERS = ApiRoute("carriers/", "additional_services_carrier_options")
    TRANSPORT_SERVICES = ApiRoute(
        "transport-services/", "additional_services_transport_services"
    )
    DETAIL = ApiRoute("<int:pk>/", "additional_services_detail")
    EXPORT = ApiRoute("export/", "additional_services_export")
