from django.db.models import QuerySet
from rest_framework.generics import get_object_or_404

from contacts.models import Contact
from contacts.selectors import ContactSelector
from contacts.serializers import ContactSerializer
from core.api.mixins import SoftDeleteResponseMixin
from core.openapi.base_views import (
    BaseListAPIView,
    BaseListCreateAPIView,
    BaseRetrieveUpdateDestroyAPIView,
)
from order.models import Client
from order.serializers.client_serializers import (
    ClientListSerializer,
    ClientRequisitesSerializer,
    ClientSerializer,
)


class ClientListCreateAPIView(BaseListCreateAPIView):
    """
    Handles the listing and creation of Client resources.
    """

    resource_name = "Client"
    schema_tags = ["Client"]
    read_serializer_class = ClientListSerializer
    write_serializer_class = ClientRequisitesSerializer
    create_response_serializer_class = ClientRequisitesSerializer
    queryset = Client.objects.active()

    serializer_class = ClientListSerializer

    def get_serializer_class(self) -> type[ClientSerializer]:
        if self.request.method == "POST":
            return self.write_serializer_class
        return self.read_serializer_class


class ClientRetrieveUpdateDestroyAPIView(
    SoftDeleteResponseMixin, BaseRetrieveUpdateDestroyAPIView
):
    """
    Handles the retrieval, update, and deletion of individual Client resources.
    """

    resource_name = "Client"
    schema_tags = ["Client"]
    read_serializer_class = ClientRequisitesSerializer
    write_serializer_class = ClientRequisitesSerializer
    delete_response_serializer_class = ClientSerializer
    queryset = Client.objects.active()

    serializer_class = ClientSerializer

    def get_serializer_class(self) -> type[ClientSerializer]:
        if self.request.method == "DELETE":
            return self.delete_response_serializer_class
        return self.read_serializer_class


class ClientContactListAPIView(BaseListAPIView):
    """
    Represents an API view for listing client contacts.
    """

    resource_name = "Client Contact"
    schema_tags = ["Client"]

    read_serializer_class = ContactSerializer
    serializer_class = ContactSerializer

    def get_queryset(self) -> QuerySet[Contact]:
        client = get_object_or_404(
            Client.objects.active(),
            pk=self.kwargs["pk"],
        )

        return ContactSelector.by_client(client.pk)
