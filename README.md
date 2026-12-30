# NetBox Oxidized Sync

`netbox-oxidized-sync` is a NetBox 4.6 plugin for inventory integration with
[Oxidized](https://github.com/ytti/oxidized). It deliberately does not manage
OLT configuration sessions: that belongs to the separate `netbox-olt-manager`
plugin.

## Capabilities

- imports Oxidized nodes without automatically creating `dcim.Device` objects;
- binds known nodes by binding, typed alias, primary/OOB address, then device
  name;
- enriches unknown nodes from the configured `nbxsync.ZabbixServer`, falling
  back to SNMP `sysObjectID`, `sysName`, and `sysDescr`;
- sends unknown devices to a review queue and creates a Device only after an
  operator selects Site and DeviceRole;
- publishes eligible active devices as an Oxidized HTTP source at
  `/api/plugins/oxidized-sync/oxidized/nodes/`.

## Installation

Install the plugin in the same Python environment as NetBox:

```shell
pip install /path/to/netbox-oxidized-sync
```

Add the plugin and configuration to NetBox `configuration.py`. The Oxidized
token is intentionally read from the environment (or a mounted secret), never
stored in this plugin's database.

```python
import os

PLUGINS = [
    # ... existing plugins ...
    "netbox_device_identification",
    "netbox_oxidized_sync",
]

PLUGINS_CONFIG = {
    "netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.example.net",
        "oxidized_token": os.environ["OXIDIZED_API_TOKEN"],
        "zabbix_server_name": "Main Zabbix",  # an nbxsync.ZabbixServer name
        "accepted_oxidized_models": ["zteolt", "bdcomolt"],
        "accepted_oxidized_groups": ["gpon"],  # empty list means all groups
        "request_timeout": 30,
        "verify_tls": True,
        # Set only when SNMP v2c fallback is permitted by local policy.
        "snmp_community": os.environ.get("OLT_SNMP_COMMUNITY", ""),
        "snmp_timeout": 5,
    },
}
```

Run the normal NetBox migration and validation commands:

```shell
python manage.py migrate netbox_oxidized_sync
python manage.py check
```

## Operating model

Use the **Discover** action under **Plugins → Oxidized Sync** to queue a
background discovery job. Existing devices receive a refreshed binding and an
Oxidized alias. Unknown nodes become `DiscoveryCandidate` records. An operator
reviews each candidate and either rejects it, merges it into an existing Device,
or onboards it. Onboarding requires Site, DeviceRole, DeviceType, and (when
provided) creates a management interface to which the selected IP is assigned.

Aliases are source-specific (`oxidized`, `zabbix_host`, `zabbix_sysname`,
`pppoe_circuit_id`, or `manual`). They preserve external identities where a
NetBox name differs from Oxidized, Zabbix, or PPPoE circuit IDs.

## Exporting to Oxidized

An active Device is exported only if all conditions are true:

1. it is active and has a primary IPv4/IPv6 or OOB address;
2. its DeviceRole has exactly one tag whose **name** is `oxidized-<group>`;
3. its DeviceType has exactly one `oxidizedmodel-<model>` tag, for example
   `oxidizedmodel-zteolt`.

The node name is the primary `DeviceAlias` with source `oxidized`, otherwise
the NetBox Device name. The endpoint returns no credentials. Give Oxidized a
NetBox API token whose owner has `dcim.view_device`, and restrict the endpoint
with the deployment's normal network ACL.

```yaml
source:
  default: http
  http:
    url: https://netbox.example.net/api/plugins/oxidized-sync/oxidized/nodes/
    scheme: https
    secure: true
    headers:
      Authorization: "Token <netbox-read-token>"
```

## Viewing a configuration

For a Device with an `OxidizedBinding`, the Device detail page exposes a
**Config** tab. It retrieves the current configuration directly from the
Oxidized `GET /node/fetch/<group>/<node>` API on every page request. The
configuration is never stored or cached in NetBox.

## Device identification

Discovery uses `netbox-device-identification` for reusable `sysObjectID` to
DCIM model resolution. Configure and refresh its catalog through
**Plugins → Device Identification → sysObjectID mappings**. This mapping
proposes a DeviceType during onboarding only; it never determines the
Oxidized model. The latter is always the `oxidizedmodel-<model>` DeviceType
tag.

## Development

The test configuration used in this workspace is under `tests/`. A local
NetBox checkout must be on `PYTHONPATH` together with this package:

```shell
ruff check .
PYTHONPATH="$PWD:/path/to/netbox" \
NETBOX_CONFIGURATION=tests.configuration \
python /path/to/netbox/netbox/manage.py test netbox_oxidized_sync.tests
```

The architecture and implementation plan are in the workspace documentation:
`docs/olt_plugins/architecture.md`, `docs/olt_plugins/device-identification.md`, `docs/olt_plugins/oxidized-sync.md`, and
`docs/olt_plugins/oxidized-sync-development-plan.md`.

## Interface addresses

Discovery and the **Sync addresses** job read each bound device configuration
once. The parser records only addresses assigned to local interfaces: management,
VLAN/SVI, loopback, routed ports, secondary addresses and static IPv6. Routes,
NTP, SNMP, syslog and ACL addresses are ignored. DHCP or BOOTP interfaces do not
invent an address from the Oxidized node record.

Supported device-type slugs are ZTE C300/C320/C620, the D-Link ipif families
already used for PPPoE, BDCOM P3310/P3608, C-Data FD1204S and Huawei types whose
slug starts with `huawei-`. `d-link-dgs-3630-28sc` is left unsupported and
produces a warning.

Observations are stored even when IPAM writes are disabled. Enable writes only
after previewing real backups:

```python
"sync_interface_addresses": False,
```

With writes enabled, the plugin creates a missing logical interface and an
unassigned or new IP only when the VRF, mask and interface are unambiguous.
It does not create prefixes or VRFs, does not change a primary or OOB IP, and
does not delete an `IPAddress`. A duplicate, mask or interface mismatch, a
missing physical interface or VRF, and an address that disappeared from a
successfully read configuration stay in **Oxidized Sync → Address conflicts**.
An operator can reassign, update a mask, unassign or delete a vanished
discovery-managed address, or close the conflict after correction. A failed
Oxidized fetch leaves the previous observations unchanged.

Preview without writing:

```shell
python manage.py preview_interface_addresses
python manage.py preview_interface_addresses ./olt.cfg --model zte-zxa10-c320
```

Apply the plugin migration before using this feature.

## PPPoE Circuit ID aliases

Each discovery run reads saved Oxidized configurations once for matching device
types, including devices that already have bindings, and reuses that text for
PPPoE aliases and interface-address sync. The job records observed
device identifiers as `pppoe_circuit_id` aliases, tags discovery-managed
records with `oxidized-config`, and updates their `last_seen`. Previously
observed aliases remain available with their last observation date.

The parser uses the NetBox device type slug. It reads ZTE C300/C320/C620
profiles, D-Link per-port settings, C-Data FD1204S named and MAC-based
formats, and the BDCOM P3310/P3608 self-defined format with the
`hostname` field enabled. For D-Link IP mode it can read the System
interface address from the backup. To supply values that are absent
from a backup, configure the relevant Device custom fields:

| Field | Type | Value |
| --- | --- | --- |
| `pppoe_ia_mac` | Text | MAC used by PPPoE IA, including the in-band MAC for ZTE |
| `pppoe_ia_ip` | Text | Switch IP used by D-Link PPPoE IA |
| `pppoe_ia_port_count` | Integer | Last physical port number when D-Link per-port overrides leave the applicability of `ports all` uncertain |

To preview extraction from the configured Oxidized server without writing to
NetBox, run `python manage.py preview_pppoe_aliases`. The command emits JSON
lines with the node, device type, values and matching directives, or warnings.
To check an exported configuration directly, pass its path and the NetBox
device type slug, for example
`python manage.py preview_pppoe_aliases ./olt.cfg --model zte-zxa10-c320`.
File preview also accepts `--olt-mac`, `--switch-ip`, and `--port-count`
for values normally provided through Device custom fields.

Open **Oxidized Sync → Alias conflicts** when an identifier is already assigned
to another device. The page shows the open count, both devices, dates and the
matching directive. An operator with change permissions for Device Alias and
Alias Conflict can transfer the record. The conflict retains the operator and
resolution time. After correcting a duplicate on the device, an operator with
change permission for Alias Conflict can select **Close after correction**.
If discovery sees the duplicate again, it creates a new open conflict.
Apply the plugin migration before using this feature.
