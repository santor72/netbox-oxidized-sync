#!/usr/bin/env python3
"""Export every NetBox device and its Oxidized aliases to a semicolon CSV."""

import csv
import os
import sys

import pynetbox


def relation_id(value):
    """Return a related object's ID whether pynetbox supplied a Record or ID."""
    if isinstance(value, dict):
        return value.get("id")
    return getattr(value, "id", value)


def primary_ip_address(value):
    """Return the address portion of a device's primary IP, if set."""
    if not value:
        return ""
    if isinstance(value, dict):
        address = value.get("address", "")
    else:
        address = getattr(value, "address", str(value))
    return address.split("/")[0]


def main():
    url = os.environ.get("NETBOX_URL")
    token = os.environ.get("NETBOX_TOKEN")
    if not url or not token:
        sys.exit("Set NETBOX_URL and NETBOX_TOKEN environment variables.")

    output_file = os.environ.get("OUTPUT_FILE", "devices.csv")
    nb = pynetbox.api(url, token=token)

    # pynetbox follows NetBox pagination for .all().
    devices = list(nb.dcim.devices.all())
    aliases_by_device = {}
    for alias in nb.plugins.oxidized_sync.aliases.all():
        aliases_by_device.setdefault(relation_id(alias.device), []).append(alias.value)

    with open(output_file, "w", newline="", encoding="utf-8-sig") as csvfile:
        writer = csv.writer(csvfile, delimiter=";")
        writer.writerow(["device_name", "device_primary_ip", "device_alias"])
        for device in devices:
            aliases = aliases_by_device.get(device.id) or [""]
            for alias in aliases:
                writer.writerow(
                    [device.name or "", primary_ip_address(device.primary_ip), alias]
                )

    print(f"Exported {len(devices)} devices to {output_file}")


if __name__ == "__main__":
    main()
