"""External clients and domain services for Oxidized synchronization."""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
from typing import Any
from urllib.parse import quote

import requests
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from netbox.plugins.utils import get_plugin_config
from netbox_device_identification.models import SysObjectIDMapping

from .choices import CandidateStatusChoices, DiscoverySourceChoices, ManagedByChoices
from .ip_addresses import supports_address_sync
from .ip_sync import sync_device_addresses
from .models import DeviceAlias, DiscoveryCandidate, OxidizedBinding, normalize_alias
from .pppoe import SUPPORTED_TYPES
from .pppoe_sync import extract_for_device, record_alias


class IntegrationError(RuntimeError):
    """An external integration returned an unusable result."""


@dataclass(frozen=True)
class OxidizedNode:
    name: str
    ip: str | None
    group: str = ""
    model: str = ""
    mtime: str = ""


@dataclass
class IdentityMatch:
    device: Any | None = None
    method: str = ""
    conflict: str = ""


class OxidizedClient:
    def __init__(self, *, url: str | None = None, token: str | None = None, timeout: int | None = None):
        self.url = (url or get_plugin_config("netbox_oxidized_sync", "oxidized_url")).rstrip("/")
        self.token = token if token is not None else get_plugin_config("netbox_oxidized_sync", "oxidized_token")
        self.timeout = timeout or int(get_plugin_config("netbox_oxidized_sync", "request_timeout", 30))
        self.verify = bool(get_plugin_config("netbox_oxidized_sync", "verify_tls", True))

    @property
    def headers(self) -> dict[str, str]:
        return (
            {"Authorization": f"Token {self.token}", "Accept": "application/json"}
            if self.token
            else {"Accept": "application/json"}
        )

    def nodes(self) -> list[OxidizedNode]:
        try:
            response = requests.get(
                f"{self.url}/nodes.json", headers=self.headers, timeout=self.timeout, verify=self.verify
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as exc:
            raise IntegrationError(f"Oxidized nodes request failed: {exc}") from exc
        except ValueError as exc:
            raise IntegrationError("Oxidized returned invalid JSON for nodes.") from exc

        if not isinstance(payload, list):
            raise IntegrationError("Oxidized nodes response must be a list.")
        accepted = set(get_plugin_config("netbox_oxidized_sync", "accepted_oxidized_models", []) or [])
        accepted_groups = set(get_plugin_config("netbox_oxidized_sync", "accepted_oxidized_groups", []) or [])
        result = []
        for item in payload:
            if not isinstance(item, dict) or not (name := str(item.get("name", "")).strip()):
                continue
            model = str(item.get("model", "")).strip()
            if accepted and model not in accepted:
                continue
            group = str(item.get("group", "")).strip()
            if accepted_groups and group not in accepted_groups:
                continue
            raw_ip = str(item.get("ip", "")).strip() or None
            try:
                ip = str(ip_address(raw_ip)) if raw_ip else None
            except ValueError:
                ip = None
            result.append(
                OxidizedNode(
                    name=name,
                    ip=ip,
                    group=group,
                    model=model,
                    mtime=str(item.get("mtime", "")).strip(),
                )
            )
        return result

    def reload(self) -> None:
        try:
            response = requests.get(
                f"{self.url}/reload", headers=self.headers, timeout=self.timeout, verify=self.verify
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise IntegrationError(f"Oxidized reload failed: {exc}") from exc

    def fetch_configuration(self, *, node_name: str, group: str = "") -> str:
        """Return the current configuration directly from Oxidized without caching it."""
        path = "/node/fetch/"
        if group:
            path += f"{quote(group, safe='')}/"
        path += quote(node_name, safe="")
        try:
            response = requests.get(
                f"{self.url}{path}",
                headers={**self.headers, "Accept": "text/plain"},
                timeout=self.timeout,
                verify=self.verify,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise IntegrationError(f"Oxidized configuration request failed: {exc}") from exc
        return response.text


class ZabbixResolver:
    """Reuse nbxsync's configured Zabbix server; never duplicate its token."""

    def resolve(self, *, ip: str | None, names: list[str]) -> dict[str, str]:
        server_name = get_plugin_config("netbox_oxidized_sync", "zabbix_server_name", "")
        if not server_name:
            return {}
        try:
            from nbxsync.models import ZabbixServer
            from nbxsync.utils import ZabbixConnection
        except ImportError:
            return {}
        server = ZabbixServer.objects.filter(name=server_name, sync_enabled=True).first()
        if not server:
            return {}
        try:
            with ZabbixConnection(server) as api:
                hosts_by_id = {}
                if ip:
                    interfaces = api.hostinterface.get(
                        output=["hostid", "ip"],
                        filter={"ip": [ip]},
                    )
                    hostids = [interface["hostid"] for interface in interfaces if interface.get("hostid")]
                    if hostids:
                        for host in api.host.get(output=["hostid", "host"], hostids=hostids):
                            hosts_by_id[host["hostid"]] = host
                if names:
                    for host in api.host.get(output=["hostid", "host"], filter={"host": names}):
                        hosts_by_id[host["hostid"]] = host
                hosts = list(hosts_by_id.values())
                if not hosts:
                    return {}
                if len(hosts) > 1:
                    raise IntegrationError("Zabbix lookup matched more than one host.")
                host = hosts[0]
                hostid = host["hostid"]
                items = api.item.get(
                    output=["key_", "lastvalue"],
                    hostids=[hostid],
                    filter={"key_": ["system.objectid", "system.name", "system.descr[sysDescr.0]"]},
                )
        except Exception as exc:
            raise IntegrationError(f"Zabbix lookup failed: {exc}") from exc
        result = {"zabbix_host": str(host.get("host", ""))}
        for item in items:
            key = item.get("key_")
            if key == "system.objectid":
                result["sys_object_id"] = str(item.get("lastvalue", ""))
            elif key == "system.name":
                result["sys_name"] = str(item.get("lastvalue", ""))
            elif key == "system.descr[sysDescr.0]":
                result["sys_descr"] = str(item.get("lastvalue", ""))
        return result


class SNMPResolver:
    """Best-effort SNMPv2 resolver used only after Zabbix has no useful OID."""

    OIDS = {
        "sys_object_id": "1.3.6.1.2.1.1.2.0",
        "sys_descr": "1.3.6.1.2.1.1.1.0",
        "sys_name": "1.3.6.1.2.1.1.5.0",
    }

    def resolve(self, host: str | None) -> dict[str, str]:
        if not host:
            return {}
        community = get_plugin_config("netbox_oxidized_sync", "snmp_community", "")
        if not community:
            return {}
        try:
            import asyncio

            from pysnmp.hlapi.v3arch.asyncio import (  # type: ignore[import-not-found]
                CommunityData,
                ContextData,
                ObjectIdentity,
                ObjectType,
                SnmpEngine,
                UdpTransportTarget,
                get_cmd,
            )

            async def _get():
                target = await UdpTransportTarget.create(
                    (host, 161), timeout=int(get_plugin_config("netbox_oxidized_sync", "snmp_timeout", 5))
                )
                error_indication, error_status, _, var_binds = await get_cmd(
                    SnmpEngine(),
                    CommunityData(community),
                    target,
                    ContextData(),
                    *(ObjectType(ObjectIdentity(oid)) for oid in self.OIDS.values()),
                )
                if error_indication:
                    raise IntegrationError(f"SNMP lookup failed for {host}: {error_indication}")
                if error_status:
                    raise IntegrationError(f"SNMP lookup failed for {host}: {error_status.prettyPrint()}")
                return {key: str(value) for key, (_, value) in zip(self.OIDS, var_binds, strict=True)}

            return asyncio.run(_get())
        except ImportError:
            return {}
        except IntegrationError:
            raise
        except Exception as exc:
            raise IntegrationError(f"SNMP lookup failed for {host}: {exc}") from exc


class IdentityResolver:
    def resolve(self, node: OxidizedNode) -> IdentityMatch:
        from dcim.models import Device

        binding = OxidizedBinding.objects.filter(node_name=node.name, group=node.group).select_related("device").first()
        if binding:
            return IdentityMatch(device=binding.device, method="binding")

        # Keep the lookup logic explicit; aliases with a group are more specific.
        normalized = " ".join(node.name.lower().split())
        aliases = DeviceAlias.objects.filter(source=DeviceAlias.Source.KEY_OXIDIZED, normalized_value=normalized)
        group_aliases = aliases.filter(external_group=node.group)
        aliases = group_aliases if group_aliases.exists() else aliases.filter(external_group="")
        alias_devices = list(aliases.select_related("device").values_list("device", flat=True).distinct())
        if len(alias_devices) == 1:
            return IdentityMatch(device=Device.objects.get(pk=alias_devices[0]), method="alias")
        if len(alias_devices) > 1:
            return IdentityMatch(conflict="Multiple Devices share the Oxidized alias.")

        if node.ip:
            devices = Device.objects.filter(
                Q(primary_ip4__address__net_host=node.ip)
                | Q(primary_ip6__address__net_host=node.ip)
                | Q(oob_ip__address__net_host=node.ip)
            ).distinct()
            if devices.count() == 1:
                return IdentityMatch(device=devices.first(), method="management_ip")
            if devices.count() > 1:
                return IdentityMatch(conflict="Management IP matches multiple Devices.")

        devices = Device.objects.filter(name__iexact=node.name)
        if devices.count() == 1:
            return IdentityMatch(device=devices.first(), method="device_name")
        if devices.count() > 1:
            return IdentityMatch(conflict="Oxidized node name matches multiple Devices.")
        return IdentityMatch()


class ModelResolver:
    """Resolve an observed sysObjectID using administrator-maintained rules."""

    def resolve(self, oid: str):
        return SysObjectIDMapping.resolve(oid)


class DiscoveryService:
    def __init__(
        self,
        *,
        oxidized: OxidizedClient | None = None,
        zabbix: ZabbixResolver | None = None,
        snmp: SNMPResolver | None = None,
    ):
        self.oxidized = oxidized or OxidizedClient()
        self.zabbix = zabbix or ZabbixResolver()
        self.snmp = snmp or SNMPResolver()
        self.identity = IdentityResolver()
        self.models = ModelResolver()
        self.errors: list[str] = []

    def _enrich_node(self, node: OxidizedNode) -> tuple[dict[str, str], list[str]]:
        """Collect external identity data without making discovery fail."""
        enrichment: dict[str, str] = {}
        errors = []
        try:
            enrichment = self.zabbix.resolve(ip=node.ip, names=[node.name])
        except IntegrationError as exc:
            errors.append(str(exc))
        if not enrichment.get("sys_object_id"):
            try:
                enrichment = {**enrichment, **self.snmp.resolve(node.ip)}
            except IntegrationError as exc:
                errors.append(str(exc))
        return enrichment, errors

    @staticmethod
    def _upsert_enrichment_aliases(device, enrichment: dict[str, str], *, now):
        errors = []
        for source, value in (
            (DeviceAlias.Source.KEY_ZABBIX_HOST, enrichment.get("zabbix_host", "")),
            (DeviceAlias.Source.KEY_ZABBIX_SYSNAME, enrichment.get("sys_name", "")),
        ):
            try:
                _upsert_discovery_alias(device, source, value, now=now)
            except ValidationError as exc:
                errors.append(str(exc))
        return errors

    def inspect_configuration(self, node, device):
        configuration = self.oxidized.fetch_configuration(node_name=node.name, group=node.group)
        return extract_for_device(device, configuration)

    def _sync_pppoe_aliases(self, device, configuration, now):
        if device.device_type.slug not in SUPPORTED_TYPES:
            return []
        extraction = extract_for_device(device, configuration)
        warnings = [extraction.warning] if extraction.warning else []
        for value, directive in sorted(extraction.aliases.items(), key=lambda item: normalize_alias(item[0])):
            try:
                record_alias(device, value, directive, now)
            except ValidationError as exc:
                warnings.extend(exc.messages)
        return warnings

    def _sync_bound_configuration(self, node, device, now):
        """Fetch a bound device configuration once and reuse it for PPPoE and IP sync."""
        slug = device.device_type.slug
        if slug not in SUPPORTED_TYPES and not supports_address_sync(slug):
            return []
        try:
            configuration = self.oxidized.fetch_configuration(node_name=node.name, group=node.group)
        except IntegrationError as exc:
            return [str(exc)]
        warnings = self._sync_pppoe_aliases(device, configuration, now)
        if supports_address_sync(slug):
            try:
                warnings.extend(sync_device_addresses(device, configuration, now))
            except Exception as exc:
                warnings.append(f"Interface address sync failed: {exc}")
        return warnings

    @transaction.atomic
    def process_node(self, node: OxidizedNode) -> tuple[str, DiscoveryCandidate | OxidizedBinding]:
        # Lock the candidate before the binding, as manual onboarding and merge do.
        candidates = DiscoveryCandidate.objects.select_for_update().filter(
            source=DiscoverySourceChoices.OXIDIZED,
            node_name=node.name,
            group=node.group,
        )
        candidate = candidates.first()
        identity = self.identity.resolve(node)
        now = timezone.now()
        if identity.device:
            binding = _upsert_binding(identity.device, node, now=now, status="matched")
            _upsert_discovery_alias(identity.device, DeviceAlias.Source.KEY_OXIDIZED, node.name, node.group, now=now)
            enrichment, errors = self._enrich_node(node)
            errors.extend(self._upsert_enrichment_aliases(identity.device, enrichment, now=now))
            config_warnings = self._sync_bound_configuration(node, identity.device, now)
            self.errors.extend(f"{node.name} ({node.group}): {warning}" for warning in config_warnings)
            errors.extend(config_warnings)
            if errors:
                binding.last_error = "; ".join(errors)
                binding.save(update_fields=("last_error", "last_updated"))
            if candidate and candidate.status != CandidateStatusChoices.REJECTED:
                candidate.status = CandidateStatusChoices.ACCEPTED
                candidate.matched_device = identity.device
                candidate.accepted_device = identity.device
                candidate.node_ip = node.ip
                candidate.oxidized_model = node.model
                candidate.last_seen = now
                candidate.conflict_reason = ""
                if isinstance(candidate.evidence, dict):
                    candidate.evidence.pop("errors", None)
                candidate.save()
            return "bound", binding

        if candidate is None:
            candidate, _ = candidates.get_or_create(
                source=DiscoverySourceChoices.OXIDIZED,
                node_name=node.name,
                group=node.group,
            )
        candidate.node_ip = node.ip
        candidate.oxidized_model = node.model
        candidate.last_seen = now
        candidate.conflict_reason = identity.conflict
        candidate.evidence = {"oxidized": {"name": node.name, "group": node.group, "model": node.model, "ip": node.ip}}
        if identity.conflict:
            candidate.status = CandidateStatusChoices.CONFLICT
            candidate.save()
            return "conflict", candidate
        if candidate.status == CandidateStatusChoices.REJECTED:
            # A rejected proposal remains rejected until an operator changes
            # it; repeated discovery must not silently return it to review.
            candidate.save(
                update_fields=("node_ip", "oxidized_model", "last_seen", "conflict_reason", "evidence", "last_updated")
            )
            return "candidate", candidate

        enrichment, errors = self._enrich_node(node)
        candidate.sys_object_id = enrichment.get("sys_object_id", "")
        candidate.sys_name = enrichment.get("sys_name", "")
        candidate.sys_descr = enrichment.get("sys_descr", "")
        candidate.zabbix_host = enrichment.get("zabbix_host", "")
        candidate.evidence["enrichment"] = enrichment
        if errors:
            candidate.evidence["errors"] = errors
        mapping = self.models.resolve(candidate.sys_object_id)
        if mapping:
            candidate.manufacturer = mapping.manufacturer
            candidate.device_type = mapping.device_type
            candidate.platform = mapping.platform
            candidate.status = CandidateStatusChoices.READY
        else:
            candidate.status = CandidateStatusChoices.ENRICHED
        candidate.save()
        return "candidate", candidate

    def run(self) -> dict[str, int]:
        totals = {"bound": 0, "candidate": 0, "conflict": 0, "error": 0}
        for node in self.oxidized.nodes():
            try:
                outcome, _ = self.process_node(node)
                totals[outcome] += 1
            except Exception as exc:
                # One malformed/conflicting node must not prevent review of all
                # other Oxidized nodes. Persist a reviewable candidate instead.
                candidate, _ = DiscoveryCandidate.objects.get_or_create(
                    source=DiscoverySourceChoices.OXIDIZED,
                    node_name=node.name,
                    group=node.group,
                )
                candidate.node_ip = node.ip
                candidate.oxidized_model = node.model
                candidate.status = CandidateStatusChoices.CONFLICT
                candidate.conflict_reason = str(exc)
                candidate.last_seen = timezone.now()
                candidate.evidence = {**candidate.evidence, "errors": [str(exc)]}
                candidate.save()
                self.errors.append(f"{node.name} ({node.group}): {exc}")
                totals["error"] += 1
        return totals


def _upsert_discovery_alias(device, source: str, value: str, group: str = "", *, now=None):
    """Create/refresh a source identity without taking ownership from a user."""
    normalized = normalize_alias(value)
    if not normalized:
        return None
    alias = (
        DeviceAlias.objects.select_for_update()
        .filter(
            source=source,
            normalized_value=normalized,
            external_group=group,
        )
        .first()
    )
    if alias and alias.device_id != device.pk:
        raise ValidationError(f"{source} alias {value!r} is already assigned to {alias.device}.")
    if alias:
        if alias.managed_by == ManagedByChoices.DISCOVERY:
            alias.value = value
            alias.last_seen = now
            # Do not demote an operator-maintained primary alias.
            if not DeviceAlias.objects.filter(
                device=device, source=source, is_primary=True, managed_by=ManagedByChoices.MANUAL
            ).exists():
                alias.is_primary = True
            alias.save()
        return alias
    primary = not DeviceAlias.objects.filter(device=device, source=source, is_primary=True).exists()
    return DeviceAlias.objects.create(
        device=device,
        source=source,
        value=value,
        external_group=group,
        is_primary=primary,
        managed_by=ManagedByChoices.DISCOVERY,
        last_seen=now,
    )


def _upsert_binding(device, node: OxidizedNode, *, now, status: str):
    """Maintain the one-to-one binding while rejecting a foreign node collision."""
    node_binding = (
        OxidizedBinding.objects.select_for_update()
        .filter(
            node_name=node.name,
            group=node.group,
        )
        .first()
    )
    if node_binding and node_binding.device_id != device.pk:
        raise ValidationError(f"Oxidized node {node.name!r} is already bound to {node_binding.device}.")
    binding = OxidizedBinding.objects.select_for_update().filter(device=device).first()
    if binding is None:
        binding = node_binding or OxidizedBinding(device=device)
    binding.node_name = node.name
    binding.group = node.group
    binding.model = node.model
    binding.node_ip = node.ip
    binding.marker = node.mtime
    binding.last_seen = now
    binding.last_sync_status = status
    binding.last_error = ""
    binding.save()
    return binding


def _validate_candidate_for_acceptance(candidate):
    if candidate.status in (CandidateStatusChoices.ACCEPTED, CandidateStatusChoices.REJECTED):
        raise ValidationError("Candidate cannot be accepted in its current state.")


def _management_address(address: str | None):
    if not address:
        return None
    host = str(ip_address(address.split("/")[0]))
    return address if "/" in address else f"{host}/{32 if ip_address(host).version == 4 else 128}"


def _assert_ip_available(cidr: str):
    from dcim.models import Device
    from ipam.models import IPAddress

    host = str(ip_address(cidr.split("/")[0]))
    if Device.objects.filter(
        Q(primary_ip4__address__net_host=host)
        | Q(primary_ip6__address__net_host=host)
        | Q(oob_ip__address__net_host=host)
    ).exists():
        raise ValidationError({"address": f"Management IP {host} is already used by another Device."})
    existing = IPAddress.objects.filter(address=cidr).first()
    if existing and existing.assigned_object_id:
        raise ValidationError({"address": f"Management IP {host} is already assigned to another object."})


@transaction.atomic
def onboard_candidate(
    *,
    candidate: DiscoveryCandidate,
    site,
    role,
    name: str,
    device_type,
    address: str | None = None,
    management_interface: str = "mgmt0",
    status: str = "active",
    tags=(),
):
    """Create a Device only after an operator explicitly accepts a candidate."""
    from dcim.choices import InterfaceTypeChoices
    from dcim.models import Device, Interface
    from ipam.models import IPAddress

    candidate = DiscoveryCandidate.objects.select_for_update().get(pk=candidate.pk)
    _validate_candidate_for_acceptance(candidate)
    if not name.strip():
        raise ValidationError("Device name is required.")
    if not device_type:
        raise ValidationError("Device type is required.")
    cidr = _management_address(address)
    if cidr:
        _assert_ip_available(cidr)
    device = Device(
        name=name.strip(), site=site, role=role, device_type=device_type, platform=candidate.platform, status=status
    )
    device.full_clean()
    device.save()
    if cidr:
        ip, _ = IPAddress.objects.get_or_create(address=cidr)
        interface = Interface.objects.create(
            device=device,
            name=(management_interface or "mgmt0").strip(),
            type=InterfaceTypeChoices.TYPE_VIRTUAL,
            mgmt_only=True,
        )
        ip.assigned_object = interface
        ip.save()
        family = ip_address(str(ip.address).split("/", 1)[0]).version
        device.primary_ip4 = ip if family == 4 else None
        device.primary_ip6 = ip if family == 6 else None
        device.full_clean()
        device.save()
    if tags:
        device.tags.set(tags)
    aliases = [
        (DeviceAlias.Source.KEY_OXIDIZED, candidate.node_name, candidate.group),
        (DeviceAlias.Source.KEY_ZABBIX_HOST, candidate.zabbix_host, ""),
        (DeviceAlias.Source.KEY_ZABBIX_SYSNAME, candidate.sys_name, ""),
    ]
    for source, value, group in aliases:
        if value:
            _upsert_discovery_alias(device, source, value, group, now=timezone.now())
    _upsert_binding(
        device,
        OxidizedNode(candidate.node_name, candidate.node_ip, candidate.group, candidate.oxidized_model),
        now=timezone.now(),
        status="onboarded",
    )
    candidate.status = CandidateStatusChoices.ACCEPTED
    candidate.accepted_device = device
    candidate.save()
    return device


@transaction.atomic
def merge_candidate(*, candidate: DiscoveryCandidate, device):
    """Accept a candidate by associating it with an existing Device."""
    candidate = DiscoveryCandidate.objects.select_for_update().get(pk=candidate.pk)
    _validate_candidate_for_acceptance(candidate)
    now = timezone.now()
    _upsert_binding(
        device,
        OxidizedNode(candidate.node_name, candidate.node_ip, candidate.group, candidate.oxidized_model),
        now=now,
        status="merged",
    )
    for source, value, group in (
        (DeviceAlias.Source.KEY_OXIDIZED, candidate.node_name, candidate.group),
        (DeviceAlias.Source.KEY_ZABBIX_HOST, candidate.zabbix_host, ""),
        (DeviceAlias.Source.KEY_ZABBIX_SYSNAME, candidate.sys_name, ""),
    ):
        _upsert_discovery_alias(device, source, value, group, now=now)
    candidate.status = CandidateStatusChoices.ACCEPTED
    candidate.accepted_device = device
    candidate.save()
    return device


@transaction.atomic
def reject_candidate(candidate: DiscoveryCandidate):
    candidate = DiscoveryCandidate.objects.select_for_update().get(pk=candidate.pk)
    if candidate.status == CandidateStatusChoices.ACCEPTED:
        raise ValidationError("An accepted candidate cannot be rejected.")
    candidate.status = CandidateStatusChoices.REJECTED
    candidate.save(update_fields=("status", "last_updated"))
    return candidate
