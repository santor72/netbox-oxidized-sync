import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ...pppoe import SUPPORTED_TYPES, extract_aliases
from ...services import DiscoveryService, IntegrationError


class Command(BaseCommand):
    help = "Preview PPPoE aliases from Oxidized or a saved configuration without changing NetBox objects."

    def add_arguments(self, parser):
        parser.add_argument("configuration", nargs="?", type=Path, help="Path to a saved configuration")
        parser.add_argument("--model", choices=sorted(SUPPORTED_TYPES), help="NetBox device type slug for the file")
        parser.add_argument("--olt-mac", default="", help="PPPoE IA MAC for the device in the file")
        parser.add_argument("--switch-ip", default="", help="PPPoE IA switch IP for the file")
        parser.add_argument("--port-count", type=int, default=0, help="Last physical port number for 'ports all'")

    def _preview_file(self, path, model, *, olt_mac, switch_ip, port_count):
        try:
            configuration = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exc:
            raise CommandError(f"Cannot read configuration {path}: {exc}") from exc
        result = extract_aliases(
            model, configuration, olt_mac=olt_mac, switch_ip=switch_ip, port_count=port_count,
        )
        self.stdout.write(json.dumps({
            "file": str(path), "model": model, "aliases": result.aliases, "warning": result.warning,
        }))

    def handle(self, *args, **options):
        path, model = options["configuration"], options["model"]
        file_settings = {name: options[name] for name in ("olt_mac", "switch_ip", "port_count")}
        if path is not None:
            if model not in SUPPORTED_TYPES:
                raise CommandError("Select a supported device type with --model when previewing a file.")
            self._preview_file(path, model, **file_settings)
            return
        if model or any(file_settings.values()):
            raise CommandError("File preview options require a configuration path.")

        service = DiscoveryService()
        for node in service.oxidized.nodes():
            device = service.identity.resolve(node).device
            if device is None or device.device_type.slug not in SUPPORTED_TYPES:
                continue
            row = {"node": node.name, "group": node.group, "device": device.pk, "model": device.device_type.slug}
            try:
                result = service.inspect_configuration(node, device)
            except IntegrationError as exc:
                row["error"] = str(exc)
            else:
                row.update(aliases=result.aliases, warning=result.warning)
            self.stdout.write(json.dumps(row))
