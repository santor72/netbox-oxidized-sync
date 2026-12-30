"""Reconcile interface addresses observed in Oxidized configurations with IPAM."""

from __future__ import annotations

from collections import Counter

from dcim.choices import InterfaceTypeChoices
from dcim.models import Device, Interface
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from extras.models import Tag
from ipam.models import VRF, IPAddress
from netbox.plugins.utils import get_plugin_config

from .choices import AddressConflictKindChoices, AddressObservationStatusChoices
from .ip_addresses import extract_addresses, supports_address_sync
from .models import AddressConflict, AddressObservation

CONFIG_TAG = "oxidized-config"
OPEN = AddressObservationStatusChoices


def apply_enabled() -> bool:
    return bool(get_plugin_config("netbox_oxidized_sync", "sync_interface_addresses", False))


def _tag():
    tag, _ = Tag.objects.get_or_create(slug=CONFIG_TAG, defaults={"name": CONFIG_TAG})
    return tag


def _managed(ip: IPAddress | None) -> bool:
    return bool(ip and ip.tags.filter(slug=CONFIG_TAG).exists())


def _prefixlen(value) -> int:
    text = str(value)
    return int(text.split("/", 1)[1]) if "/" in text else (32 if ":" not in text else 128)


def _same_mask(ip: IPAddress, cidr: str) -> bool:
    return _prefixlen(ip.address) == _prefixlen(cidr)


def _normalize_name(value: str) -> str:
    return (value or "").replace(" ", "").lower()


def _owner_device(ip: IPAddress):
    assigned = ip.assigned_object
    return getattr(assigned, "device", None)


def _primary_devices(ip: IPAddress):
    return Device.objects.filter(Q(primary_ip4=ip) | Q(primary_ip6=ip) | Q(oob_ip=ip))


def _find_vrf(name: str):
    if not name:
        return None, None
    matches = list(VRF.objects.filter(name__iexact=name)[:2])
    if len(matches) == 1:
        return matches[0], None
    return None, AddressConflictKindChoices.MISSING_VRF


def _find_interface(device, name: str):
    wanted = _normalize_name(name)
    matches = [iface for iface in device.interfaces.all() if _normalize_name(iface.name) == wanted]
    if len(matches) == 1:
        return matches[0]
    return None


def _open_conflict(observation, kind, now, *, ip=None, owner=None, detail=""):
    conflict, created = AddressConflict.objects.get_or_create(
        observation=observation,
        resolved_at=None,
        defaults={
            "kind": kind,
            "ip_address": ip,
            "owner": owner,
            "observed_device": observation.device,
            "detail": detail[:2000],
            "first_seen": now,
            "last_seen": now,
        },
    )
    if not created:
        conflict.kind = kind
        conflict.ip_address = ip
        conflict.owner = owner
        conflict.detail = detail[:2000]
        conflict.last_seen = now
        conflict.save(update_fields=("kind", "ip_address", "owner", "detail", "last_seen", "last_updated"))
    observation.status = OPEN.CONFLICT if kind != AddressConflictKindChoices.VANISHED else OPEN.STALE
    observation.save(update_fields=("status", "last_updated"))
    return conflict


def _resolve_conflicts(observation, user=None):
    AddressConflict.objects.filter(observation=observation, resolved_at__isnull=True).update(
        resolved_at=timezone.now(),
        resolved_by=user,
        last_updated=timezone.now(),
    )


def _ensure_interface(observation, *, create: bool):
    interface = _find_interface(observation.device, observation.interface_name)
    if interface or not create or not observation.logical:
        return interface
    interface = Interface.objects.create(
        device=observation.device,
        name=observation.interface_name,
        type=InterfaceTypeChoices.TYPE_VIRTUAL,
        mgmt_only=observation.management,
    )
    interface.tags.add(_tag())
    return interface


def _assign(ip: IPAddress, interface: Interface, observation: AddressObservation):
    ip.assigned_object = interface
    ip.status = "active"
    if observation.secondary:
        ip.role = "secondary"
    elif observation.interface_name.lower().startswith("loopback"):
        ip.role = "loopback"
    ip.full_clean()
    ip.save()
    ip.tags.add(_tag())
    observation.ip_address = ip
    observation.interface = interface
    observation.status = OPEN.APPLIED
    observation.save(update_fields=("ip_address", "interface", "status", "last_updated"))


@transaction.atomic
def reconcile_observation(observation: AddressObservation, now, *, apply: bool, force: bool = False):
    observation = (
        AddressObservation.objects.select_for_update(of=("self",)).select_related("device").get(pk=observation.pk)
    )
    if observation.status == OPEN.IGNORED and not force:
        observation.last_seen = now
        observation.save(update_fields=("last_seen", "last_updated"))
        return observation

    vrf, vrf_error = _find_vrf(observation.vrf_name)
    if vrf_error:
        _open_conflict(observation, vrf_error, now, detail=f"VRF {observation.vrf_name} is not present in NetBox.")
        return observation

    duplicates = AddressObservation.objects.filter(
        device=observation.device,
        host=observation.host,
        vrf_name=observation.vrf_name,
    ).exclude(pk=observation.pk).exclude(status=OPEN.STALE)
    if duplicates.exists():
        _open_conflict(
            observation,
            AddressConflictKindChoices.DUPLICATE,
            now,
            detail="The same address is configured on more than one interface of this device.",
        )
        return observation

    interface = _find_interface(observation.device, observation.interface_name)
    if interface is None and not observation.logical:
        _open_conflict(
            observation,
            AddressConflictKindChoices.MISSING_INTERFACE,
            now,
            detail=f"Physical interface {observation.interface_name} does not exist on {observation.device}.",
        )
        return observation

    ips = list(IPAddress.objects.select_for_update().filter(vrf=vrf, address__net_host=observation.host))
    if len(ips) > 1:
        _open_conflict(
            observation,
            AddressConflictKindChoices.DUPLICATE,
            now,
            ip=ips[0],
            owner=_owner_device(ips[0]),
            detail="More than one IPAM object already uses this address in the VRF.",
        )
        return observation

    ip = ips[0] if ips else None
    if ip is not None:
        observation.ip_address = ip
        owner = _owner_device(ip)
        assigned_name = getattr(ip.assigned_object, "name", "")
        same_interface = owner == observation.device and _normalize_name(assigned_name) == _normalize_name(
            observation.interface_name
        )
        exact = bool(ip.assigned_object_id) and same_interface and _same_mask(ip, observation.address)
        if exact:
            observation.interface = ip.assigned_object
            observation.status = OPEN.APPLIED
            observation.save(update_fields=("ip_address", "interface", "status", "last_updated"))
            _resolve_conflicts(observation)
            return observation
        if _primary_devices(ip).exists():
            _open_conflict(
                observation,
                AddressConflictKindChoices.PRIMARY_IP,
                now,
                ip=ip,
                owner=owner,
                detail="The address is a device primary or OOB IP and does not match the observed assignment.",
            )
            return observation
        if not _same_mask(ip, observation.address):
            _open_conflict(
                observation,
                AddressConflictKindChoices.MASK,
                now,
                ip=ip,
                owner=owner,
                detail=f"IPAM mask {ip.address} differs from observed {observation.address}.",
            )
            return observation
        if ip.assigned_object_id and not same_interface:
            kind = (
                AddressConflictKindChoices.DUPLICATE
                if owner != observation.device
                else AddressConflictKindChoices.INTERFACE
            )
            _open_conflict(
                observation,
                kind,
                now,
                ip=ip,
                owner=owner,
                detail=f"The address is already assigned to {ip.assigned_object}.",
            )
            return observation
        if not apply and not force:
            observation.status = OPEN.PENDING
            observation.save(update_fields=("ip_address", "status", "last_updated"))
            return observation
        interface = _ensure_interface(observation, create=True)
        if interface is None:
            _open_conflict(
                observation,
                AddressConflictKindChoices.MISSING_INTERFACE,
                now,
                ip=ip,
                detail=f"Interface {observation.interface_name} is missing.",
            )
            return observation
        _assign(ip, interface, observation)
        _resolve_conflicts(observation)
        return observation

    if not apply and not force:
        observation.status = OPEN.PENDING
        observation.save(update_fields=("status", "last_updated"))
        return observation

    interface = _ensure_interface(observation, create=True)
    if interface is None:
        _open_conflict(
            observation,
            AddressConflictKindChoices.MISSING_INTERFACE,
            now,
            detail=f"Interface {observation.interface_name} is missing.",
        )
        return observation
    created = IPAddress(address=observation.address, vrf=vrf, status="active")
    created.full_clean()
    created.save()
    _assign(created, interface, observation)
    _resolve_conflicts(observation)
    return observation


@transaction.atomic
def sync_device_addresses(device, configuration: str, now) -> list[str]:
    slug = device.device_type.slug
    if not supports_address_sync(slug):
        return []
    extraction = extract_addresses(slug, configuration)
    warnings = [extraction.warning] if extraction.warning else []
    if not extraction.supported:
        return warnings

    apply = apply_enabled()
    seen = set()
    host_keys = Counter((item.host, item.vrf) for item in extraction.addresses)
    for item in extraction.addresses:
        observation, _ = AddressObservation.objects.select_for_update().get_or_create(
            device=device,
            host=item.host,
            vrf_name=item.vrf,
            interface_name=item.interface,
            defaults={
                "address": item.address,
                "secondary": item.secondary,
                "logical": item.logical,
                "management": item.management,
                "directive": item.directive,
                "last_seen": now,
            },
        )
        observation.address = item.address
        observation.secondary = item.secondary
        observation.logical = item.logical
        observation.management = item.management
        observation.directive = item.directive
        observation.last_seen = now
        observation.save()
        seen.add(observation.pk)
        if host_keys[(item.host, item.vrf)] > 1:
            _open_conflict(
                observation,
                AddressConflictKindChoices.DUPLICATE,
                now,
                detail="The same address is configured on more than one interface of this device.",
            )
            continue
        try:
            reconcile_observation(observation, now, apply=apply)
        except ValidationError as exc:
            warnings.extend(exc.messages)
            _open_conflict(observation, AddressConflictKindChoices.MANUAL, now, detail="; ".join(exc.messages))

    if extraction.complete:
        stale = AddressObservation.objects.select_for_update().filter(device=device).exclude(pk__in=seen).exclude(
            status=OPEN.IGNORED
        )
        for observation in stale:
            observation.status = OPEN.STALE
            observation.save(update_fields=("status", "last_updated"))
            _open_conflict(
                observation,
                AddressConflictKindChoices.VANISHED,
                now,
                ip=observation.ip_address,
                owner=device,
                detail="The address is no longer present in the saved configuration.",
            )
    return warnings


def _locked_conflict(conflict):
    # ip_address and owner are nullable. Joining them makes PostgreSQL reject
    # FOR UPDATE on the nullable side of the outer join.
    conflict = AddressConflict.objects.select_for_update(of=("self",)).get(pk=conflict.pk)
    if conflict.resolved_at:
        raise ValidationError("This address conflict is no longer open.")
    return conflict


@transaction.atomic
def apply_address_conflict(conflict, user):
    conflict = _locked_conflict(conflict)
    reconcile_observation(conflict.observation, timezone.now(), apply=True, force=True)
    conflict.observation.refresh_from_db()
    if conflict.observation.status != OPEN.APPLIED:
        raise ValidationError("The address still cannot be applied.")
    _resolve_conflicts(conflict.observation, user)


@transaction.atomic
def reassign_address_conflict(conflict, user):
    conflict = _locked_conflict(conflict)
    observation = conflict.observation
    ip = conflict.ip_address or observation.ip_address
    if ip is None:
        raise ValidationError("There is no IP address to reassign.")
    if _primary_devices(ip).exclude(pk=observation.device_id).exists():
        raise ValidationError("The address is the primary IP of another device.")
    interface = _ensure_interface(observation, create=True)
    if interface is None:
        raise ValidationError("The observed interface is missing.")
    if not _same_mask(ip, observation.address):
        ip.address = observation.address
    _assign(ip, interface, observation)
    _resolve_conflicts(observation, user)


@transaction.atomic
def update_address_mask(conflict, user):
    conflict = _locked_conflict(conflict)
    observation = conflict.observation
    ip = conflict.ip_address or observation.ip_address
    if ip is None:
        raise ValidationError("There is no IP address to update.")
    if _primary_devices(ip).exists():
        raise ValidationError("A primary IP mask cannot be changed automatically.")
    ip.address = observation.address
    ip.full_clean()
    ip.save()
    reconcile_observation(observation, timezone.now(), apply=True, force=True)
    observation.refresh_from_db()
    if observation.status != OPEN.APPLIED:
        raise ValidationError("The address mask was updated, but the assignment is still unresolved.")
    _resolve_conflicts(observation, user)


@transaction.atomic
def unassign_vanished_address(conflict, user):
    conflict = _locked_conflict(conflict)
    if conflict.kind != AddressConflictKindChoices.VANISHED:
        raise ValidationError("Only a vanished address can be unassigned from this action.")
    observation = conflict.observation
    ip = observation.ip_address
    if ip is None:
        _resolve_conflicts(observation, user)
        return
    if not _managed(ip):
        raise ValidationError("Only an address managed by Oxidized sync can be unassigned.")
    if _primary_devices(ip).exists():
        raise ValidationError("A primary IP cannot be unassigned.")
    ip.assigned_object = None
    ip.status = "deprecated"
    ip.save()
    observation.interface = None
    observation.status = OPEN.STALE
    observation.save(update_fields=("interface", "status", "last_updated"))
    _resolve_conflicts(observation, user)


@transaction.atomic
def delete_vanished_address(conflict, user):
    conflict = _locked_conflict(conflict)
    observation = conflict.observation
    ip = observation.ip_address
    if conflict.kind != AddressConflictKindChoices.VANISHED or ip is None:
        raise ValidationError("Only a vanished discovery-managed address can be deleted.")
    if not _managed(ip):
        raise ValidationError("Only an address created by Oxidized sync can be deleted.")
    if _primary_devices(ip).exists():
        raise ValidationError("A primary IP cannot be deleted.")
    observation.ip_address = None
    observation.interface = None
    observation.save(update_fields=("ip_address", "interface", "last_updated"))
    ip.delete()
    _resolve_conflicts(observation, user)


@transaction.atomic
def close_address_conflict(conflict, user):
    conflict = _locked_conflict(conflict)
    conflict.resolved_at = timezone.now()
    conflict.resolved_by = user
    conflict.save(update_fields=("resolved_at", "resolved_by", "last_updated"))
