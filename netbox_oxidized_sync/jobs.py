from django.utils import timezone
from netbox.jobs import JobRunner

from .choices import SyncDirectionChoices, SyncStatusChoices
from .ip_addresses import supports_address_sync
from .ip_sync import sync_device_addresses
from .models import OxidizedBinding, SyncRun
from .services import DiscoveryService, OxidizedClient


class DiscoverOxidizedNodesJob(JobRunner):
    class Meta:
        name = "Discover Oxidized nodes"

    def run(self, *args, **kwargs):
        sync_run = SyncRun.objects.create(direction=SyncDirectionChoices.DISCOVERY, job=getattr(self, "job", None))
        try:
            self.logger.info("Starting Oxidized discovery")
            service = DiscoveryService()
            totals = service.run()
            sync_run.totals = totals
            sync_run.warnings = service.errors
            sync_run.status = SyncStatusChoices.COMPLETED
            self.logger.info("Oxidized discovery completed: %s", totals)
        except Exception as exc:
            sync_run.status = SyncStatusChoices.FAILED
            sync_run.errors = [str(exc)]
            self.logger.error("Oxidized discovery failed: %s", exc)
            raise
        finally:
            sync_run.completed = timezone.now()
            sync_run.save()


class SyncInterfaceAddressesJob(JobRunner):
    class Meta:
        name = "Sync interface addresses"

    def run(self, *args, **kwargs):
        sync_run = SyncRun.objects.create(direction=SyncDirectionChoices.ADDRESSES, job=getattr(self, "job", None))
        oxidized = OxidizedClient()
        totals = {"devices": 0, "warnings": 0, "errors": 0}
        warnings = []
        try:
            now = timezone.now()
            for binding in OxidizedBinding.objects.select_related("device", "device__device_type"):
                if not supports_address_sync(binding.device.device_type.slug):
                    continue
                totals["devices"] += 1
                try:
                    configuration = oxidized.fetch_configuration(node_name=binding.node_name, group=binding.group)
                    device_warnings = sync_device_addresses(binding.device, configuration, now)
                except Exception as exc:
                    totals["errors"] += 1
                    warnings.append(f"{binding.node_name} ({binding.group}): {exc}")
                    continue
                if device_warnings:
                    totals["warnings"] += len(device_warnings)
                    warnings.extend(f"{binding.node_name} ({binding.group}): {warning}" for warning in device_warnings)
            sync_run.totals = totals
            sync_run.warnings = warnings
            sync_run.status = SyncStatusChoices.COMPLETED
            self.logger.info("Interface address sync completed: %s", totals)
        except Exception as exc:
            sync_run.status = SyncStatusChoices.FAILED
            sync_run.errors = [str(exc)]
            self.logger.error("Interface address sync failed: %s", exc)
            raise
        finally:
            sync_run.completed = timezone.now()
            sync_run.save()


class ReloadOxidizedJob(JobRunner):
    """Manual reload Job. Automatic deduplication is introduced in phase 6."""

    class Meta:
        name = "Reload Oxidized nodes"

    def run(self, *args, **kwargs):
        sync_run = SyncRun.objects.create(direction=SyncDirectionChoices.RELOAD, job=getattr(self, "job", None))
        try:
            OxidizedClient().reload()
            sync_run.status = SyncStatusChoices.COMPLETED
            self.logger.info("Oxidized node list reloaded")
        except Exception as exc:
            sync_run.status = SyncStatusChoices.FAILED
            sync_run.errors = [str(exc)]
            self.logger.error("Oxidized reload failed: %s", exc)
            raise
        finally:
            sync_run.completed = timezone.now()
            sync_run.save()
