from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from netbox.api.viewsets import NetBoxModelViewSet
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .. import filtersets
from ..models import (
    AddressConflict,
    AddressObservation,
    DeviceAlias,
    DiscoveryCandidate,
    OxidizedBinding,
    SyncRun,
    normalize_alias,
)
from .serializers import (
    AddressConflictSerializer,
    AddressObservationSerializer,
    DeviceAliasSerializer,
    DiscoveryCandidateSerializer,
    OxidizedBindingSerializer,
    SyncRunSerializer,
)


class DeviceAliasViewSet(NetBoxModelViewSet):
    queryset = DeviceAlias.objects.select_related("device")
    serializer_class = DeviceAliasSerializer
    filterset_class = filtersets.DeviceAliasFilterSet


class OxidizedBindingViewSet(NetBoxModelViewSet):
    queryset = OxidizedBinding.objects.select_related("device")
    serializer_class = OxidizedBindingSerializer
    filterset_class = filtersets.OxidizedBindingFilterSet


class DiscoveryCandidateViewSet(NetBoxModelViewSet):
    queryset = DiscoveryCandidate.objects.select_related("manufacturer", "device_type", "platform")
    serializer_class = DiscoveryCandidateSerializer
    filterset_class = filtersets.DiscoveryCandidateFilterSet


class SyncRunViewSet(NetBoxModelViewSet):
    queryset = SyncRun.objects.all()
    serializer_class = SyncRunSerializer
    filterset_class = filtersets.SyncRunFilterSet


class AddressObservationViewSet(NetBoxModelViewSet):
    queryset = AddressObservation.objects.select_related("device", "ip_address", "interface")
    serializer_class = AddressObservationSerializer
    filterset_class = filtersets.AddressObservationFilterSet
    http_method_names = ["get", "head", "options"]


class AddressConflictViewSet(NetBoxModelViewSet):
    queryset = AddressConflict.objects.select_related("observation", "ip_address", "owner", "observed_device")
    serializer_class = AddressConflictSerializer
    filterset_class = filtersets.AddressConflictFilterSet
    http_method_names = ["get", "head", "options"]


class ResolveDeviceByAliasView(APIView):
    """Resolve a Device from an alias without restricting its source."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_perm("dcim.view_device"):
            return Response({"detail": "Permission denied."}, status=status.HTTP_403_FORBIDDEN)

        name = request.query_params.get("name", "")
        normalized_name = normalize_alias(name)
        if not normalized_name:
            return Response(
                {"name": ["This query parameter is required and cannot be blank."]},
                status=status.HTTP_400_BAD_REQUEST,
            )

        aliases = list(
            DeviceAlias.objects.filter(normalized_value=normalized_name)
            .select_related("device")
            .order_by("source", "external_group", "value")
        )
        devices = {alias.device_id: alias.device for alias in aliases}
        if not devices:
            return Response(
                {"detail": "No DeviceAlias matches this name.", "name": name, "normalized_name": normalized_name},
                status=status.HTTP_404_NOT_FOUND,
            )
        if len(devices) != 1:
            return Response(
                {
                    "detail": "Alias matches more than one Device.",
                    "name": name,
                    "normalized_name": normalized_name,
                    "device_ids": sorted(devices),
                },
                status=status.HTTP_409_CONFLICT,
            )

        device = next(iter(devices.values()))
        return Response(
            {
                "name": name,
                "normalized_name": normalized_name,
                "device": {"id": device.pk, "name": device.name, "display": str(device)},
                "aliases": [
                    {
                        "id": alias.pk,
                        "source": alias.source,
                        "value": alias.value,
                        "external_group": alias.external_group,
                        "is_primary": alias.is_primary,
                    }
                    for alias in aliases
                ],
            }
        )


@method_decorator(never_cache, name="dispatch")
class OxidizedHTTPSourceView(APIView):
    """Token-authenticated, read-only Oxidized HTTP source."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_perm("dcim.view_device"):
            return JsonResponse({"detail": "Permission denied."}, status=403)
        from ..export import render_oxidized_nodes

        return JsonResponse(render_oxidized_nodes(), safe=False)
