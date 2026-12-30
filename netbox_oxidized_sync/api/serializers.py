from netbox.api.serializers import NetBoxModelSerializer

from ..models import AddressConflict, AddressObservation, DeviceAlias, DiscoveryCandidate, OxidizedBinding, SyncRun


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


class AddressObservationSerializer(NetBoxModelSerializer):
    class Meta:
        model = AddressObservation
        fields = "__all__"


class AddressConflictSerializer(NetBoxModelSerializer):
    class Meta:
        model = AddressConflict
        fields = "__all__"
