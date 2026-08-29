from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from netbox.api.viewsets import NetBoxModelViewSet
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from .. import filtersets
from ..models import DeviceAlias, DiscoveryCandidate, OxidizedBinding, SyncRun
from .serializers import (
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


@method_decorator(never_cache, name="dispatch")
class OxidizedHTTPSourceView(APIView):
    """Token-authenticated, read-only Oxidized HTTP source."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.has_perm("dcim.view_device"):
            return JsonResponse({"detail": "Permission denied."}, status=403)
        from ..export import render_oxidized_nodes

        return JsonResponse(render_oxidized_nodes(), safe=False)
