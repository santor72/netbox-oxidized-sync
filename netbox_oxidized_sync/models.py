from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from netbox.models import NetBoxModel

from .choices import (
    AddressConflictKindChoices,
    AddressObservationStatusChoices,
    AliasSourceChoices,
    CandidateStatusChoices,
    DiscoverySourceChoices,
    ManagedByChoices,
    SyncDirectionChoices,
    SyncStatusChoices,
)


def normalize_alias(value: str) -> str:
    return " ".join((value or "").strip().lower().split())


class DeviceAlias(NetBoxModel):
    Source = AliasSourceChoices

    device = models.ForeignKey("dcim.Device", on_delete=models.CASCADE, related_name="oxidized_aliases")
    source = models.CharField(max_length=32, choices=AliasSourceChoices)
    value = models.CharField(max_length=255)
    normalized_value = models.CharField(max_length=255, editable=False)
    external_group = models.CharField(max_length=100, blank=True, default="")
    is_primary = models.BooleanField(default=False)
    managed_by = models.CharField(max_length=16, choices=ManagedByChoices, default=ManagedByChoices.MANUAL)
    last_seen = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("source", "value")
        constraints = (
            models.UniqueConstraint(
                fields=("source", "normalized_value", "external_group"),
                name="netbox_oxidized_sync_alias_source_value_group_unique",
            ),
            models.UniqueConstraint(
                fields=("device", "source"),
                condition=Q(is_primary=True),
                name="netbox_oxidized_sync_alias_one_primary_per_source",
            ),
        )

    def __str__(self):
        return f"{self.device}: {self.value} ({self.get_source_display()})"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:devicealias", args=[self.pk])

    def clean(self):
        super().clean()
        if not (self.value or "").strip():
            raise ValidationError({"value": "Alias value cannot be blank."})
        self.normalized_value = normalize_alias(self.value)
        self.external_group = (self.external_group or "").strip()

    def save(self, *args, **kwargs):
        self.normalized_value = normalize_alias(self.value)
        self.external_group = (self.external_group or "").strip()
        super().save(*args, **kwargs)


class OxidizedBinding(NetBoxModel):
    device = models.OneToOneField("dcim.Device", on_delete=models.CASCADE, related_name="oxidized_binding")
    node_name = models.CharField(max_length=255)
    group = models.CharField(max_length=100, blank=True, default="")
    model = models.CharField(max_length=100, blank=True)
    node_ip = models.GenericIPAddressField(blank=True, null=True)
    marker = models.CharField(max_length=255, blank=True)
    last_seen = models.DateTimeField(blank=True, null=True)
    last_sync_status = models.CharField(max_length=32, blank=True)
    last_error = models.TextField(blank=True)

    class Meta:
        ordering = ("node_name", "group")
        constraints = (
            models.UniqueConstraint(
                fields=("node_name", "group"), name="netbox_oxidized_sync_binding_node_group_unique"
            ),
        )

    def __str__(self):
        return f"{self.node_name} → {self.device}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:oxidizedbinding", args=[self.pk])


class DiscoveryCandidate(NetBoxModel):
    source = models.CharField(max_length=32, choices=DiscoverySourceChoices, default=DiscoverySourceChoices.OXIDIZED)
    node_name = models.CharField(max_length=255)
    group = models.CharField(max_length=100, blank=True, default="")
    node_ip = models.GenericIPAddressField(blank=True, null=True)
    oxidized_model = models.CharField(max_length=100, blank=True)
    sys_object_id = models.CharField(max_length=255, blank=True)
    sys_name = models.CharField(max_length=255, blank=True)
    sys_descr = models.TextField(blank=True)
    zabbix_host = models.CharField(max_length=255, blank=True)
    manufacturer = models.ForeignKey(
        "dcim.Manufacturer", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )
    device_type = models.ForeignKey(
        "dcim.DeviceType", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )
    platform = models.ForeignKey("dcim.Platform", on_delete=models.SET_NULL, blank=True, null=True, related_name="+")
    matched_device = models.ForeignKey(
        "dcim.Device", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )
    status = models.CharField(max_length=32, choices=CandidateStatusChoices, default=CandidateStatusChoices.NEW)
    conflict_reason = models.TextField(blank=True)
    evidence = models.JSONField(default=dict, blank=True)
    last_seen = models.DateTimeField(default=timezone.now)
    accepted_device = models.ForeignKey(
        "dcim.Device", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )

    class Meta:
        ordering = ("-last_seen", "node_name")
        constraints = (
            models.UniqueConstraint(
                fields=("source", "node_name", "group"), name="netbox_oxidized_sync_candidate_source_node_group_unique"
            ),
        )

    def __str__(self):
        return f"{self.node_name} ({self.get_status_display()})"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:discoverycandidate", args=[self.pk])


class SyncRun(NetBoxModel):
    job = models.ForeignKey("core.Job", on_delete=models.SET_NULL, blank=True, null=True, related_name="+")
    direction = models.CharField(max_length=16, choices=SyncDirectionChoices)
    status = models.CharField(max_length=16, choices=SyncStatusChoices, default=SyncStatusChoices.RUNNING)
    started = models.DateTimeField(default=timezone.now)
    completed = models.DateTimeField(blank=True, null=True)
    options = models.JSONField(default=dict, blank=True)
    totals = models.JSONField(default=dict, blank=True)
    warnings = models.JSONField(default=list, blank=True)
    errors = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ("-started",)

    def __str__(self):
        return f"{self.get_direction_display()} {self.started:%Y-%m-%d %H:%M}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:syncrun", args=[self.pk])


class AliasConflict(NetBoxModel):
    alias = models.ForeignKey(DeviceAlias, on_delete=models.CASCADE, related_name="conflicts")
    owner = models.ForeignKey("dcim.Device", on_delete=models.CASCADE, related_name="+")
    observed_device = models.ForeignKey("dcim.Device", on_delete=models.CASCADE, related_name="+")
    directive = models.CharField(max_length=512)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ("-last_seen", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("alias", "owner", "observed_device"),
                condition=Q(resolved_at__isnull=True),
                name="oxidized_sync_open_alias_conflict_unique",
            ),
        )

    def __str__(self):
        return f"{self.alias.value}: {self.owner} → {self.observed_device}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:aliasconflict_list")


class AddressObservation(NetBoxModel):
    device = models.ForeignKey("dcim.Device", on_delete=models.CASCADE, related_name="oxidized_addresses")
    interface_name = models.CharField(max_length=100)
    address = models.CharField(max_length=64)
    host = models.CharField(max_length=64)
    vrf_name = models.CharField(max_length=100, blank=True, default="")
    secondary = models.BooleanField(default=False)
    logical = models.BooleanField(default=False)
    management = models.BooleanField(default=False)
    directive = models.CharField(max_length=512, blank=True)
    status = models.CharField(
        max_length=16,
        choices=AddressObservationStatusChoices,
        default=AddressObservationStatusChoices.PENDING,
    )
    last_seen = models.DateTimeField(blank=True, null=True)
    ip_address = models.ForeignKey(
        "ipam.IPAddress", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )
    interface = models.ForeignKey(
        "dcim.Interface", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )

    class Meta:
        ordering = ("device", "interface_name", "host")
        constraints = (
            models.UniqueConstraint(
                fields=("device", "host", "vrf_name", "interface_name"),
                name="oxidized_sync_address_observation_unique",
            ),
        )

    def __str__(self):
        return f"{self.device}: {self.address} on {self.interface_name}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:addressobservation", args=[self.pk])


class AddressConflict(NetBoxModel):
    kind = models.CharField(max_length=32, choices=AddressConflictKindChoices)
    observation = models.ForeignKey(AddressObservation, on_delete=models.CASCADE, related_name="conflicts")
    ip_address = models.ForeignKey(
        "ipam.IPAddress", on_delete=models.SET_NULL, blank=True, null=True, related_name="+"
    )
    owner = models.ForeignKey("dcim.Device", on_delete=models.SET_NULL, blank=True, null=True, related_name="+")
    observed_device = models.ForeignKey("dcim.Device", on_delete=models.CASCADE, related_name="+")
    detail = models.TextField(blank=True)
    first_seen = models.DateTimeField()
    last_seen = models.DateTimeField()
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ("-last_seen", "pk")
        constraints = (
            models.UniqueConstraint(
                fields=("observation",),
                condition=Q(resolved_at__isnull=True),
                name="oxidized_sync_open_address_conflict_unique",
            ),
        )

    def __str__(self):
        return f"{self.observation.address}: {self.get_kind_display()}"

    def get_absolute_url(self):
        return reverse("plugins:netbox_oxidized_sync:addressconflict_list")
