#!/usr/bin/env python3
"""Export NetBox devices, Oxidized aliases, and coordinates to CSV or JSON."""

import argparse
import csv
import json
import os
import sys

import pynetbox

EXPORT_FIELDS = ("device_name", "device_primary_ip", "device_alias", "latitude", "longitude")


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


def coordinates(record):
    """Return a complete latitude and longitude pair, including zero values."""
    latitude = getattr(record, "latitude", None)
    longitude = getattr(record, "longitude", None)
    if latitude not in (None, "") and longitude not in (None, ""):
        return latitude, longitude
    return None


def location_coordinates(nb):
    """Read coordinates for DCIM locations from the NetBox Map plugin."""
    try:
        return {
            relation_id(record.location): coordinates(record) for record in nb.plugins.map.location_coordinates.all()
        }
    except pynetbox.RequestError as error:
        if error.req.status_code != 404:
            raise
        return {}


def export_rows(devices, aliases_by_device, coordinates_by_device):
    for device in devices:
        aliases = aliases_by_device.get(device.id) or [""]
        latitude, longitude = coordinates_by_device[device.id] or ("", "")
        primary_ip = primary_ip_address(device.primary_ip)
        for alias in aliases:
            yield device.name or "", primary_ip, alias, latitude, longitude


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("csv", "json"), default="csv", help="Output format (default: csv).")
    args = parser.parse_args(argv)

    url = os.environ.get("NETBOX_URL")
    token = os.environ.get("NETBOX_TOKEN")
    if not url or not token:
        sys.exit("Set NETBOX_URL and NETBOX_TOKEN environment variables.")

    output_file = os.environ.get("OUTPUT_FILE", f"devices.{args.format}")
    nb = pynetbox.api(url, token=token)

    # pynetbox follows NetBox pagination for .all().
    devices = list(nb.dcim.devices.all())
    aliases_by_device = {}
    for alias in nb.plugins.oxidized_sync.aliases.all():
        aliases_by_device.setdefault(relation_id(alias.device), []).append(alias.value)

    coordinates_by_device = {device.id: coordinates(device) for device in devices}
    missing_coordinates = [device for device in devices if coordinates_by_device[device.id] is None]
    if any(device.location for device in missing_coordinates):
        locations = location_coordinates(nb)
        for device in missing_coordinates:
            coordinates_by_device[device.id] = locations.get(relation_id(device.location))

    missing_coordinates = [device for device in missing_coordinates if coordinates_by_device[device.id] is None]
    if any(device.site for device in missing_coordinates):
        sites = {site.id: coordinates(site) for site in nb.dcim.sites.all()}
        for device in missing_coordinates:
            coordinates_by_device[device.id] = sites.get(relation_id(device.site))

    rows = export_rows(devices, aliases_by_device, coordinates_by_device)
    if args.format == "json":
        records = [dict(zip(EXPORT_FIELDS, row, strict=True)) for row in rows]
        with open(output_file, "w", encoding="utf-8") as jsonfile:
            json.dump(records, jsonfile, ensure_ascii=False, indent=2)
            jsonfile.write("\n")
    else:
        with open(output_file, "w", newline="", encoding="utf-8-sig") as csvfile:
            writer = csv.writer(csvfile, delimiter=";")
            writer.writerow(EXPORT_FIELDS)
            writer.writerows(rows)

    print(f"Exported {len(devices)} devices to {output_file}")


if __name__ == "__main__":
    main()
