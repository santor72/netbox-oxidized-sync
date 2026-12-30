import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from ...ip_addresses import extract_addresses, supports_address_sync
from ...models import OxidizedBinding
from ...services import IntegrationError, OxidizedClient


class Command(BaseCommand):
    help = "Preview interface addresses from Oxidized or a saved configuration without changing IPAM."

    def add_arguments(self, parser):
        parser.add_argument("configuration", nargs="?", type=Path, help="Path to a saved configuration")
        parser.add_argument("--model", help="NetBox device type slug for the file")

    def handle(self, *args, **options):
        path, model = options["configuration"], options["model"]
        if path is not None:
            if not model or not supports_address_sync(model):
                raise CommandError("Select a supported device type with --model when previewing a file.")
            try:
                configuration = path.read_text(encoding="utf-8-sig")
            except (OSError, UnicodeError) as exc:
                raise CommandError(f"Cannot read configuration {path}: {exc}") from exc
            result = extract_addresses(model, configuration)
            self.stdout.write(json.dumps(self._payload(result, file=str(path), model=model)))
            return
        if model:
            raise CommandError("File preview options require a configuration path.")

        oxidized = OxidizedClient()
        for binding in OxidizedBinding.objects.select_related("device", "device__device_type"):
            slug = binding.device.device_type.slug
            if not supports_address_sync(slug):
                continue
            row = {"node": binding.node_name, "group": binding.group, "device": binding.device_id, "model": slug}
            try:
                configuration = oxidized.fetch_configuration(node_name=binding.node_name, group=binding.group)
            except IntegrationError as exc:
                row["error"] = str(exc)
            else:
                row.update(self._payload(extract_addresses(slug, configuration)))
            self.stdout.write(json.dumps(row))

    @staticmethod
    def _payload(result, **extra):
        return {
            **extra,
            "supported": result.supported,
            "complete": result.complete,
            "warning": result.warning,
            "addresses": [
                {
                    "interface": item.interface,
                    "address": item.address,
                    "vrf": item.vrf,
                    "secondary": item.secondary,
                    "directive": item.directive,
                }
                for item in result.addresses
            ],
        }
