from netbox.api.serializers import NetBoxModelSerializer

from ..models import DeviceAlias, DiscoveryCandidate, OxidizedBinding, SyncRun


class DeviceAliasSerializer(NetBoxModelSerializer):
    class Meta:
        model = DeviceAlias
        fields = "__all__"


class OxidizedBindingSerializer(NetBoxModelSerializer):
    class Meta:
        model = OxidizedBinding
        fields = "__all__"


class DiscoveryCandidateSerializer(NetBoxModelSerializer):
    class Meta:
        model = DiscoveryCandidate
        fields = "__all__"


class SyncRunSerializer(NetBoxModelSerializer):
    class Meta:
        model = SyncRun
        fields = "__all__"
