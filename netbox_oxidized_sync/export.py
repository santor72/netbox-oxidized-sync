from ipaddress import ip_address

from dcim.models import Device

from .models import DeviceAlias


class ExportValidationError(ValueError):
    """A Device is intentionally ineligible for the Oxidized HTTP source."""


def _management_ip(device):
    for address in (device.primary_ip4, device.primary_ip6, device.oob_ip):
        if address:
            return str(ip_address(str(address.address).split("/", 1)[0]))
    return None


def _tag_value(tags, prefix):
    matching = [tag.name for tag in tags if tag.name.startswith(prefix)]
    if len(matching) > 1:
        raise ExportValidationError(f"Object has more than one {prefix}<value> tag.")
    if not matching:
        return None
    value = matching[0].removeprefix(prefix).strip()
    if not value or not all(char.isalnum() or char in "_.-" for char in value):
        raise ExportValidationError(f"Object has an invalid {prefix}<value> tag.")
    return value


def _oxidized_group(role):
    return _tag_value(role.tags.all(), "oxidized-")


def _oxidized_model(device_type):
    model = _tag_value(device_type.tags.all(), "oxidizedmodel-")
    if not model:
        raise ExportValidationError("DeviceType must have one valid oxidizedmodel-<model> tag.")
    return model


def render_oxidized_device(device):
    """Render one Device or explain why it cannot be exported."""
    ip = _management_ip(device)
    if not ip:
        raise ExportValidationError("Device has no usable primary or OOB IP address.")
    group = _oxidized_group(device.role)
    if not group:
        raise ExportValidationError("DeviceRole must have exactly one valid oxidized-<group> tag name.")
    model = _oxidized_model(device.device_type)
    if hasattr(device, "oxidized_binding") and device.oxidized_binding.last_sync_status == "conflict":
        raise ExportValidationError("Oxidized binding has an unresolved export conflict.")
    alias = next(
        (
            item
            for item in device.oxidized_aliases.all()
            if item.source == DeviceAlias.Source.KEY_OXIDIZED and item.is_primary
        ),
        None,
    )
    return {
        "name": alias.value if alias else device.name,
        "ip": ip,
        "model": model,
        "group": group,
    }


def render_oxidized_nodes():
    devices = (
        Device.objects.filter(status="active")
        .select_related("primary_ip4", "primary_ip6", "oob_ip", "device_type", "role")
        .prefetch_related("role__tags", "device_type__tags", "oxidized_aliases")
    )
    output = []
    for device in devices:
        try:
            output.append(render_oxidized_device(device))
        except ExportValidationError:
            continue
    return output
