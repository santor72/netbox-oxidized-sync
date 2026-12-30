import django_filters
from django.db.models import Q
from netbox.filtersets import NetBoxModelFilterSet

from .choices import CandidateStatusChoices
from .models import AddressConflict, AddressObservation, DeviceAlias, DiscoveryCandidate, OxidizedBinding, SyncRun


class DeviceAliasFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = DeviceAlias
        fields = ("id", "device_id", "source", "managed_by", "is_primary")

    def search(self, queryset, name, value):
        return queryset.filter(value__icontains=value)


class OxidizedBindingFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = OxidizedBinding
        fields = ("id", "device_id", "group", "model")

    def search(self, queryset, name, value):
        return queryset.filter(node_name__icontains=value)


class DiscoveryCandidateFilterSet(NetBoxModelFilterSet):
    has_error = django_filters.BooleanFilter(method="filter_has_error")

    class Meta:
        model = DiscoveryCandidate
        fields = ("id", "source", "group", "status", "oxidized_model", "manufacturer_id", "device_type_id")

    def search(self, queryset, name, value):
        return queryset.filter(node_name__icontains=value)

    def filter_has_error(self, queryset, name, value):
        if value is None:
            return queryset
        errors = Q(conflict_reason__gt="") | Q(evidence__has_key="errors")
        return queryset.filter(errors) if value else queryset.exclude(errors)


class DiscoveryCandidateQueueFilterSet(DiscoveryCandidateFilterSet):
    status = django_filters.MultipleChoiceFilter(choices=CandidateStatusChoices)

    def filter_queryset(self, queryset):
        queryset = super().filter_queryset(queryset)
        if self.form.cleaned_data.get("status"):
            return queryset
        return queryset.exclude(status__in=(CandidateStatusChoices.ACCEPTED, CandidateStatusChoices.REJECTED))


class AddressObservationFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = AddressObservation
        fields = ("id", "device_id", "status", "vrf_name", "interface_name")

    def search(self, queryset, name, value):
        return queryset.filter(
            Q(address__icontains=value) | Q(interface_name__icontains=value) | Q(host__icontains=value)
        )


class AddressConflictFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = AddressConflict
        fields = ("id", "kind", "observed_device_id")

    def search(self, queryset, name, value):
        return queryset.filter(Q(observation__address__icontains=value) | Q(detail__icontains=value))


class SyncRunFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = SyncRun
        fields = ("id", "direction", "status")
