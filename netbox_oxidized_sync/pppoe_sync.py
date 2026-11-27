"""Persist observations made from Oxidized configurations."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from extras.models import Tag

from .choices import ManagedByChoices
from .models import AliasConflict, DeviceAlias, normalize_alias
from .pppoe import extract_aliases

SOURCE = DeviceAlias.Source.PPPOE_CIRCUIT_ID
CONFIG_TAG = "oxidized-config"


def extract_for_device(device, configuration):
    fields = device.custom_field_data
    port_count = fields.get("pppoe_ia_port_count")
    if not isinstance(port_count, int):
        port_count = 0
    return extract_aliases(
        device.device_type.slug,
        configuration,
        olt_mac=str(fields.get("pppoe_ia_mac") or ""),
        switch_ip=str(fields.get("pppoe_ia_ip") or ""),
        port_count=port_count,
    )


@transaction.atomic
def record_alias(device, value, directive, now):
    normalized = normalize_alias(value)
    if not normalized or len(value) > 255:
        raise ValidationError("Invalid PPPoE device identifier length.")

    alias, created = DeviceAlias.objects.select_for_update().get_or_create(
        source=SOURCE,
        normalized_value=normalized,
        external_group="",
        defaults={
            "device": device,
            "value": value,
            "managed_by": ManagedByChoices.DISCOVERY,
            "last_seen": now,
        },
    )
    if alias.device_id != device.pk:
        conflict, new = AliasConflict.objects.get_or_create(
            alias=alias,
            owner_id=alias.device_id,
            observed_device=device,
            resolved_at=None,
            defaults={"directive": directive[:512], "first_seen": now, "last_seen": now},
        )
        if not new and conflict.last_seen <= now:
            conflict.last_seen = now
            conflict.directive = directive[:512]
            conflict.save(update_fields=("last_seen", "directive", "last_updated"))
        return

    if alias.managed_by == ManagedByChoices.DISCOVERY:
        if not created and (alias.last_seen is None or alias.last_seen <= now):
            alias.last_seen = now
            alias.value = value
            alias.save(update_fields=("last_seen", "value", "last_updated"))
        tag, _ = Tag.objects.get_or_create(slug=CONFIG_TAG, defaults={"name": CONFIG_TAG})
        alias.tags.add(tag)


@transaction.atomic
def transfer_alias(conflict, user):
    # Discovery also locks the alias before touching its conflicts.
    alias = DeviceAlias.objects.select_for_update().get(pk=conflict.alias_id)
    conflict = AliasConflict.objects.select_for_update().get(pk=conflict.pk)
    if conflict.resolved_at or alias.device_id != conflict.owner_id:
        raise ValidationError("The owner of this alias has already changed.")

    alias.device = conflict.observed_device
    alias.last_seen = conflict.last_seen
    if alias.is_primary and DeviceAlias.objects.filter(
        device=alias.device, source=alias.source, is_primary=True
    ).exists():
        alias.is_primary = False
    alias.save()
    AliasConflict.objects.filter(alias=alias, owner_id=conflict.owner_id, resolved_at=None).update(
        resolved_at=timezone.now(), resolved_by=user,
    )


@transaction.atomic
def close_alias_conflict(conflict, user):
    alias = DeviceAlias.objects.select_for_update().get(pk=conflict.alias_id)
    now = timezone.now()
    updated = AliasConflict.objects.filter(
        pk=conflict.pk, owner_id=alias.device_id, resolved_at__isnull=True,
    ).update(resolved_at=now, resolved_by=user, last_updated=now)
    if not updated:
        raise ValidationError("This alias conflict is no longer open.")
