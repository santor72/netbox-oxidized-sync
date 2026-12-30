import django_tables2 as tables
from netbox.tables import NetBoxTable, columns

from .models import AddressObservation, DeviceAlias, DiscoveryCandidate, OxidizedBinding, SyncRun


class DeviceAliasTable(NetBoxTable):
    value = tables.Column(linkify=True)
    device = tables.Column(linkify=True)

    class Meta(NetBoxTable.Meta):
        model = DeviceAlias
        fields = (
            "pk",
            "value",
            "source",
            "external_group",
            "device",
            "is_primary",
            "managed_by",
            "last_seen",
            "actions",
        )


class OxidizedBindingTable(NetBoxTable):
    node_name = tables.Column(linkify=True)
    device = tables.Column(linkify=True)

    class Meta(NetBoxTable.Meta):
        model = OxidizedBinding
        fields = ("pk", "node_name", "group", "model", "node_ip", "device", "last_seen", "last_sync_status", "actions")


class DiscoveryCandidateTable(NetBoxTable):
    node_name = tables.Column(linkify=True)
    actions = columns.ActionsColumn(actions=(), visible=False)

    class Meta(NetBoxTable.Meta):
        model = DiscoveryCandidate
        fields = (
            "pk",
            "node_name",
            "source",
            "group",
            "node_ip",
            "oxidized_model",
            "sys_object_id",
            "device_type",
            "status",
            "last_seen",
        )


class AddressObservationTable(NetBoxTable):
    address = tables.Column(linkify=True)
    device = tables.Column(linkify=True)
    ip_address = tables.Column(linkify=True)
    interface = tables.Column(linkify=True)
    actions = columns.ActionsColumn(actions=("changelog",))

    class Meta(NetBoxTable.Meta):
        model = AddressObservation
        fields = (
            "pk",
            "address",
            "device",
            "interface_name",
            "vrf_name",
            "secondary",
            "status",
            "ip_address",
            "interface",
            "last_seen",
        )


class SyncRunTable(NetBoxTable):
    started = tables.Column(linkify=True)
    actions = columns.ActionsColumn(actions=(), visible=False)

    class Meta(NetBoxTable.Meta):
        model = SyncRun
        fields = ("pk", "direction", "status", "started", "completed")
