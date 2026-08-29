from django.utils import timezone
from netbox.jobs import JobRunner

from .choices import SyncDirectionChoices, SyncStatusChoices
from .models import SyncRun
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
