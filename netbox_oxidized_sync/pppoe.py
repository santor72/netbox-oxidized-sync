"""Extract device-level PPPoE identities from saved configurations."""

import re
from dataclasses import dataclass, field
from ipaddress import ip_address

ZTE = {"zte-c300", "zte-zxa10-c320", "zte-zxa10-c620"}
DLINK = {
    "d-link-des-1210-26-me", "d-link-des-1210-28-me-b2",
    "d-link-des-3200-28-c1", "d-link-des-3200-52-c1",
    "d-link-dgs-1110-06-me", "d-link-dgs-1210-28-me-a1",
    "d-link-dgs-1210-28-me-a3", "d-link-dgs-3120-24sc-a2",
    "d-link-dgs-3420-26sc-a2",
}
CDATA = {"c-data-fd1204s-r2-dap"}
BDCOM = {"bdcom-p3310b", "bdcom-p3310c", "bdcom-p3310d", "bdcom-p3608-2te"}
SUPPORTED_TYPES = ZTE | DLINK | CDATA | BDCOM


@dataclass
class Extraction:
    aliases: dict[str, str] = field(default_factory=dict)
    warning: str = ""


def _last(lines, pattern):
    for line in reversed(lines):
        match = re.fullmatch(pattern, line, re.IGNORECASE)
        if match:
            return match, line
    return None, ""


def _enabled(lines, pattern):
    match, _ = _last(lines, rf"(no )?{pattern}")
    return match is not None and match[1] is None


def _value(lines, pattern):
    match, line = _last(lines, pattern)
    return (match[1], line) if match else ("", "")


def _zte(slug, configuration, olt_mac):
    global_lines = []
    interfaces = {}
    profiles = {}
    formats = {}
    block = global_lines
    for raw in configuration.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line in {"!", "$", "exit", "end"}:
            block = global_lines
        elif match := re.fullmatch(r"interface ((?:gpon-onu_|vport-)\S+)", line, re.IGNORECASE):
            block = interfaces.setdefault(match[1], [])
        elif match := re.fullmatch(r"port-identification operator-profile (\S+)", line, re.IGNORECASE):
            block = profiles.setdefault(match[1], [])
        elif match := re.fullmatch(r"port-identification format-profile (\S+)", line, re.IGNORECASE):
            block = formats.setdefault(match[1].lower(), [])
        elif raw == line:
            block = global_lines
            block.append(line)
        else:
            block.append(line)

    node_formats = {"dsl-forum-pon"}
    for name, commands in formats.items():
        if _enabled(commands, r"(?:port-identification )?add variable (?:standard )?access-node-id(?: .+)?"):
            node_formats.add(name)

    if slug == "zte-zxa10-c620":
        profile, _ = _value(global_lines, r"port-identification operator-profile global (\S+)")
        bound_profiles = {profile}
        for commands in interfaces.values():
            bound_profiles.update(
                match[1] for line in commands
                if (match := re.fullmatch(r"port-identification operator-profile service-port \d+ (\S+)", line, re.I))
            )
        active = bool(_active_vlans(global_lines)) and any(
            _value(profiles[name], r"port-identification format pon (\S+)")[0].lower() in node_formats
            and _enabled(profiles[name], r"pppoe-intermediate-agent enable")
            for name in bound_profiles.intersection(profiles)
        )
    else:
        globally_enabled = _enabled(global_lines, r"pppoe-intermediate-agent enable") or _active_vlans(global_lines)
        active = globally_enabled and any(
            _enabled(commands, rf"pppoe-intermediate-agent enable vport {vport}")
            for commands in interfaces.values()
            for vport in _formatted_vports(commands, node_formats)
        )
    if not active:
        return Extraction()

    source, source_line = _value(global_lines, r"port-identification access-node-id-type (\S+)")
    if source.lower() == "access-node-name":
        value, line = _value(global_lines, r"port-identification access-node-name (.+)")
    elif source.lower() == "hostname":
        value, line = _value(global_lines, r"hostname (\S+)")
    elif source.lower() == "inband-mac" or (not source and slug != "zte-zxa10-c620"):
        return _mac_alias(olt_mac, source_line, "ZTE requires the in-band MAC from the device.")
    else:
        return Extraction(warning="ZTE access-node ID source is unresolved.")
    return Extraction({value: line}) if value else Extraction(warning="ZTE access-node ID is missing.")


def _active_vlans(lines):
    active = set()
    pattern = r"(no )?pppoe-intermediate-agent vlan ([\d,-]+)(?: (enable|disable))?"
    for line in lines:
        if match := re.fullmatch(pattern, line, re.IGNORECASE):
            vlans = set(_ports(match[2]))
            if match[1] or (match[3] or "").lower() == "disable":
                active.difference_update(vlans)
            else:
                active.update(vlans)
    return active


def _formatted_vports(lines, node_formats):
    formats = {}
    for line in lines:
        pattern = r"(no )?port-identification format (\S+) vport ([\d,-]+)"
        if match := re.fullmatch(pattern, line, re.IGNORECASE):
            for port in _ports(match[3]):
                formats[port] = not match[1] and match[2].lower() in node_formats
    return [port for port, uses_node_id in formats.items() if uses_node_id]


def _dlink(slug, lines, olt_mac, switch_ip, port_count):
    prefix = "config pppoe circuit_id_insertion"
    state, _ = _value(lines, rf"{prefix} state (enable|disable)")
    if state.lower() != "enable":
        return Extraction()
    if not switch_ip:
        switch_ip, _ = _value(lines, r"config ipif System ipaddress ([^/ ]+)(?:[/ ].*)?")
    enabled = {}
    formats = {}
    all_enabled = False
    all_format = None
    result = Extraction()
    for line in lines:
        match = re.fullmatch(rf"{prefix} ports (\S+)\s+(.+)", line, re.IGNORECASE)
        if not match:
            continue
        ports, commands = match.groups()
        leading = re.match(r"state (enable|disable)(?: |$)", commands, re.IGNORECASE)
        if leading:
            commands = commands[leading.end():]
        state = leading[1] if leading else None
        # Quoted values can contain the word state.
        circuit = re.fullmatch(
            r'circuit_id\s+(\S+)(?:\s+(?!state\s+(?:enable|disable)$)("[^"]*"|\S.*?))?'
            r'(?:\s+state\s+(enable|disable))?',
            commands, re.IGNORECASE,
        )
        if circuit:
            mode, value, trailing_state = circuit.groups()
            state = trailing_state or state
            port_format = mode.lower(), (value or "").strip('"'), line
        if ports.lower() == "all":
            if state:
                all_enabled = state.lower() == "enable"
                enabled.clear()
            if circuit:
                all_format = port_format
                formats.clear()
            continue
        for port in _ports(re.sub(r"(?<!\d)1:(?=\d)", "", ports)):
            if state:
                enabled[port] = state.lower() == "enable"
            if circuit:
                formats[port] = port_format

    explicit_ports = enabled.keys() | formats.keys()
    if 0 < port_count <= 9999:
        ports = set(range(1, port_count + 1))
    else:
        ports = explicit_ports
        if all_enabled and all_format and not any(
            enabled.get(port, all_enabled) and formats.get(port, all_format) == all_format
            for port in explicit_ports
        ):
            if explicit_ports:
                result.warning = "D-Link requires the port count to check 'ports all' on unlisted ports."
            else:
                ports = {None}
    active_formats = dict.fromkeys(
        formats.get(port, all_format) for port in sorted(ports) if enabled.get(port, all_enabled)
    )
    active_formats.pop(None, None)
    for mode, value, line in active_formats:
        if mode == "mac":
            mac = _mac_alias(olt_mac, line, "D-Link requires the switch MAC.")
            result.aliases.update(mac.aliases)
            result.warning = mac.warning or result.warning
        elif mode == "ip":
            try:
                address = str(ip_address(switch_ip))
            except ValueError:
                result.warning = "D-Link requires the switch IP used by PPPoE IA."
            else:
                result.aliases.setdefault(address, line)
        elif mode == "udf" or (mode == "vendor3" and slug.startswith("d-link-dgs-1210-28-me-")):
            if value:
                result.aliases.setdefault(value, line)
    return result


def _ports(value):
    for part in value.split(","):
        if match := re.fullmatch(r"(\d{1,4})(?:-(\d{1,4}))?", part):
            first, last = match.groups()
            yield from range(int(first), int(last or first) + 1)


def _mac_alias(mac, line, warning):
    if re.fullmatch(r"(?:[\da-f]{2}[:-]){5}[\da-f]{2}|(?:[\da-f]{4}\.){2}[\da-f]{4}|[\da-f]{12}", mac, re.I):
        return Extraction({mac: line})
    return Extraction(warning=warning)


def extract_aliases(slug, configuration, *, olt_mac="", switch_ip="", port_count=0):
    lines = [line.strip() for line in configuration.splitlines() if line.strip()]
    if slug in ZTE:
        return _zte(slug, configuration, olt_mac)
    if slug in DLINK:
        return _dlink(slug, lines, olt_mac, switch_ip, port_count)
    if slug in CDATA:
        return _cdata(lines, olt_mac)
    if slug in BDCOM:
        return _bdcom(configuration)
    return Extraction()


def _cdata(lines, olt_mac):
    if not _enabled(lines, r"pppoe agent enable"):
        return Extraction()
    mode, line = _value(lines, r'pppoe agent format ("[^"]+"|\S+)')
    if mode.lower() in {"type2", "type4", "type5"}:
        return _mac_alias(olt_mac, line, "C-Data requires the OLT MAC for this PPPoE format.")
    if mode.lower() in {"type1", "type3"}:
        return Extraction()
    name = re.escape(mode.strip('"'))
    template, _ = _value(lines, rf'pppoe agent format add (?:ascii|binary) name "{name}" cid "([^"]+)"(?: .*)?')
    if not template:
        return Extraction(warning="C-Data PPPoE Circuit ID format is unresolved.")
    if re.search(r"\bhostname\b", template, re.I):
        hostname, line = _value(lines, r'sysname ("[^"]+"|\S+)')
        return Extraction({hostname.strip('"'): line}) if hostname else Extraction(warning="C-Data sysname is missing.")
    return Extraction()


def _bdcom(configuration):
    global_lines = [line.rstrip() for line in configuration.splitlines() if line and not line[0].isspace()]
    if not _enabled(global_lines, r"pppoe intermediate-agent(?: enable)?"):
        return Extraction()
    mode, _ = _value(global_lines, r"pppoe intermediate-agent type self-defined circuit-id (.+)")
    if not mode:
        return Extraction(warning="BDCOM PPPoE Circuit ID format is unresolved.")
    if "hostname" in mode.lower().split():
        hostname, line = _value(global_lines, r'hostname ("[^"]+"|\S+)')
        return Extraction({hostname.strip('"'): line}) if hostname else Extraction(warning="BDCOM hostname is missing.")
    return Extraction()
