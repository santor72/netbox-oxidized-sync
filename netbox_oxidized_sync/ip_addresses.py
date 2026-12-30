"""Extract local interface addresses from saved device configurations."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field

from .pppoe import DLINK

ZTE_C3XX = {"zte-c300", "zte-zxa10-c320"}
ZTE_C620 = {"zte-zxa10-c620"}
CDATA = {"c-data-fd1204s-r2-dap"}
BDCOM = {"bdcom-p3310b", "bdcom-p3310c", "bdcom-p3310d", "bdcom-p3608-2te"}
UNSUPPORTED_WARNINGS = {
    "d-link-dgs-3630-28sc": "D-Link DGS-3630 uses a different CLI and is not parsed for interface addresses.",
}
SUPPORTED_TYPES = ZTE_C3XX | ZTE_C620 | DLINK | CDATA | BDCOM

_BLOCK_END = {"!", "#", "$", "exit", "end", "return"}
_FHRP = re.compile(r"\b(?:vrrp|hsrp|standby)\b", re.IGNORECASE)
_IPV4 = r"(?:\d{1,3}\.){3}\d{1,3}"
_MASK_OR_PREFIX = rf"(?:{_IPV4}|\d{{1,2}})"


@dataclass(frozen=True)
class ObservedAddress:
    interface: str
    address: str
    host: str
    vrf: str
    secondary: bool
    directive: str
    logical: bool
    management: bool


@dataclass
class AddressExtraction:
    addresses: list[ObservedAddress] = field(default_factory=list)
    warning: str = ""
    supported: bool = True
    complete: bool = True


def supports_address_sync(slug: str) -> bool:
    return slug in SUPPORTED_TYPES or slug.startswith("huawei-") or slug in UNSUPPORTED_WARNINGS


def extract_addresses(slug: str, configuration: str) -> AddressExtraction:
    if slug in UNSUPPORTED_WARNINGS:
        return AddressExtraction(supported=False, complete=False, warning=UNSUPPORTED_WARNINGS[slug])
    if slug in DLINK:
        return _dlink(configuration)
    if slug in ZTE_C3XX:
        return _block_family(configuration, family="zte")
    if slug in ZTE_C620:
        return _block_family(configuration, family="zte-c620")
    if slug in CDATA:
        return _block_family(configuration, family="cdata")
    if slug in BDCOM:
        return _block_family(configuration, family="bdcom")
    if slug.startswith("huawei-"):
        return _block_family(configuration, family="huawei")
    return AddressExtraction(supported=False, complete=False)


def _usable_host(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
        return None
    if address.version == 4 and int(address) == 0xFFFFFFFF:
        return None
    return address


def _prefix_length(mask: str, version: int) -> int | None:
    if mask.isdigit():
        length = int(mask)
        limit = 32 if version == 4 else 128
        return length if 0 <= length <= limit else None
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return None


def _cidr(host: str, mask: str) -> str | None:
    address = _usable_host(host)
    if address is None:
        return None
    length = _prefix_length(mask, address.version)
    if length is None:
        return None
    return f"{address}/{length}"


def _split_address(token: str) -> tuple[str, str] | None:
    if "/" not in token:
        return None
    host, mask = token.split("/", 1)
    return host, mask


def _canonical_interface(family: str, raw: str) -> str:
    name = " ".join(raw.split())
    if family in {"zte", "zte-c620", "bdcom"}:
        if match := re.fullmatch(r"vlan\s*(\d+)", name, re.IGNORECASE):
            return f"vlan{match[1]}"
        if match := re.fullmatch(r"supervlan\s*(\d+)", name, re.IGNORECASE):
            return f"supervlan{match[1]}"
    if family == "cdata":
        if match := re.fullmatch(r"vlanif\s*(\d+)", name, re.IGNORECASE):
            return f"vlanif{match[1]}"
        if name.lower() == "mgmt":
            return "mgmt"
    return name


def _is_logical(family: str, name: str) -> bool:
    lowered = name.lower()
    if family == "dlink":
        return True
    if re.fullmatch(r"(?:vlan|vlanif|supervlan)\d+", lowered):
        return True
    if lowered.startswith("loopback"):
        return True
    return lowered in {"mng1", "mgmt", "mgmt_eth", "system", "null0"}


def _is_management(name: str) -> bool:
    lowered = name.lower()
    return lowered in {"mng1", "mgmt", "mgmt_eth", "system"} or lowered.startswith("meth")


def _observed(
    family: str, interface: str, cidr: str, vrf: str, secondary: bool, directive: str
) -> ObservedAddress | None:
    host = cidr.split("/", 1)[0]
    if _usable_host(host) is None:
        return None
    return ObservedAddress(
        interface=interface,
        address=cidr,
        host=str(ipaddress.ip_address(host)),
        vrf=vrf,
        secondary=secondary,
        directive=directive[:512],
        logical=_is_logical(family, interface),
        management=_is_management(interface),
    )


def _dlink(configuration: str) -> AddressExtraction:
    result = AddressExtraction()
    current: dict[tuple[str, str], ObservedAddress] = {}
    for raw in configuration.splitlines():
        line = raw.strip()
        if not line or line.startswith(("!", "#")):
            continue
        dhcp = re.fullmatch(r"config ipif (\S+) (?:dhcp|bootp)\b.*", line, re.IGNORECASE)
        if dhcp:
            result.warning = (
                result.warning
                or f"D-Link interface {dhcp[1]} uses DHCP or BOOTP; no static address was recorded."
            )
            continue
        match = re.fullmatch(
            rf"config ipif (\S+) ipaddress (\S+)(?: ({_IPV4}))?(?: .*)?",
            line,
            re.IGNORECASE,
        )
        family = 4
        if not match:
            match = re.fullmatch(r"config ipif (\S+) ipv6 ipv6address (\S+)(?: .*)?", line, re.IGNORECASE)
            family = 6
        if not match:
            if re.match(r"config ipif \S+ .*\bipaddress\b", line, re.IGNORECASE):
                result.complete = False
                result.warning = result.warning or f"Unparsed D-Link address directive: {line}"
            continue
        name, token = match[1], match[2]
        dotted = match[3] if family == 4 else None
        parsed = _split_address(token)
        if parsed:
            host, mask = parsed
        elif dotted:
            host, mask = token, dotted
        else:
            result.complete = False
            result.warning = result.warning or f"D-Link address is missing a mask: {line}"
            continue
        cidr = _cidr(host, mask)
        if cidr is None:
            continue
        interface = name
        observed = _observed("dlink", interface, cidr, "", False, line)
        if observed:
            current[(interface.lower(), observed.host)] = observed
    result.addresses = list(current.values())
    return result


def _block_family(configuration: str, *, family: str) -> AddressExtraction:
    result = AddressExtraction()
    blocks: dict[str, list[str]] = {}
    current = ""
    for raw in configuration.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.lower() in _BLOCK_END:
            current = ""
            continue
        if match := re.fullmatch(r"interface\s+(.+)", stripped, re.IGNORECASE):
            current = _canonical_interface(family, match[1])
            blocks.setdefault(current, [])
            continue
        if current and (raw[:1].isspace() or _address_directive(stripped)):
            blocks[current].append(stripped)
            continue
        current = ""

    addresses: list[ObservedAddress] = []
    for interface, lines in blocks.items():
        parsed, warning, complete = _parse_block(family, interface, lines)
        addresses.extend(parsed)
        if warning and not result.warning:
            result.warning = warning
        result.complete = result.complete and complete
    result.addresses = addresses
    return result


def _address_directive(line: str) -> bool:
    return bool(
        re.match(
            r"(?:no |undo )?(?:ip address|ipv6 address|ip binding vpn-instance|ip vrf forwarding)\b",
            line,
            re.IGNORECASE,
        )
    )


def _parse_block(family: str, interface: str, lines: list[str]) -> tuple[list[ObservedAddress], str, bool]:
    vrf = "mng" if family == "zte-c620" and interface.lower() == "mgmt_eth" else ""
    ipv4: list[ObservedAddress] = []
    ipv6: list[ObservedAddress] = []
    warning = ""
    complete = True

    def replace(bucket: list[ObservedAddress], item: ObservedAddress) -> None:
        bucket[:] = [existing for existing in bucket if existing.host != item.host]
        bucket.append(item)

    for line in lines:
        if _FHRP.search(line):
            continue
        if match := re.fullmatch(r"(?:ip binding vpn-instance|ip vrf forwarding) (\S+)", line, re.IGNORECASE):
            vrf = match[1]
            continue
        if re.fullmatch(r"(?:undo ip binding vpn-instance|no ip vrf forwarding)(?: \S+)?", line, re.IGNORECASE):
            vrf = ""
            continue
        if re.fullmatch(r"(?:no|undo) ip address(?: dhcp)?", line, re.IGNORECASE):
            ipv4.clear()
            continue
        if re.fullmatch(r"(?:no|undo) ipv6 address", line, re.IGNORECASE):
            ipv6.clear()
            continue
        if match := re.fullmatch(
            rf"(?:no|undo) ip address ({_IPV4})(?:/{_MASK_OR_PREFIX}| {_MASK_OR_PREFIX})?(?: .*)?",
            line,
            re.IGNORECASE,
        ):
            host = str(ipaddress.ip_address(match[1])) if _usable_host(match[1]) else match[1]
            ipv4[:] = [item for item in ipv4 if item.host != host]
            continue
        if match := re.fullmatch(r"(?:no|undo) ipv6 address (\S+)", line, re.IGNORECASE):
            host = match[1].split("/", 1)[0]
            try:
                host = str(ipaddress.ip_address(host))
            except ValueError:
                pass
            ipv6[:] = [item for item in ipv6 if item.host != host]
            continue
        if re.fullmatch(r"ip address (?:dhcp|bootp)\b.*", line, re.IGNORECASE):
            warning = warning or f"{interface} uses DHCP or BOOTP; no static address was recorded."
            continue

        parsed = _parse_address_line(line)
        if parsed is None:
            if re.match(r"(?:ip|ipv6) address\b", line, re.IGNORECASE):
                complete = False
                warning = warning or f"Unparsed address directive on {interface}: {line}"
            continue
        host, mask, secondary, version = parsed
        cidr = _cidr(host, mask)
        if cidr is None:
            continue
        observed = _observed(family, interface, cidr, vrf, secondary, line)
        if observed is None:
            continue
        replace(ipv6 if version == 6 else ipv4, observed)

    # VRF directives can appear after the address. Apply the final interface VRF.
    finalized = [
        ObservedAddress(
            interface=item.interface,
            address=item.address,
            host=item.host,
            vrf=vrf,
            secondary=item.secondary,
            directive=item.directive,
            logical=item.logical,
            management=item.management,
        )
        for item in (*ipv4, *ipv6)
    ]
    return finalized, warning, complete


def _parse_address_line(line: str) -> tuple[str, str, bool, int] | None:
    if match := re.fullmatch(
        rf"ip address ({_IPV4})(?:/({_MASK_OR_PREFIX})| ({_MASK_OR_PREFIX}))?(?:\s+(sub|secondary))?\s*",
        line,
        re.IGNORECASE,
    ):
        host, cidr_mask, dotted_mask, flag = match.groups()
        mask = cidr_mask or dotted_mask
        if not mask:
            return None
        return host, mask, bool(flag), 4
    if match := re.fullmatch(
        r"ipv6 address ([0-9A-Fa-f:.]+)(?:/(\d{1,3})|\s+(\d{1,3}))?(?:\s+(?:sub|secondary))?\s*",
        line,
        re.IGNORECASE,
    ):
        host, cidr_mask, plain_mask = match.groups()
        mask = cidr_mask or plain_mask
        if not mask or _usable_host(host) is None:
            return None
        return host, mask, False, 6
    return None
