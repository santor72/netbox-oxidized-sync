from netbox.plugins import PluginConfig


class OxidizedSyncConfig(PluginConfig):
    name = "netbox_oxidized_sync"
    verbose_name = "Oxidized Sync"
    description = "Oxidized discovery, device onboarding, and HTTP source export"
    version = "0.1.0"
    author = "NetBox OLT project"
    base_url = "oxidized-sync"
    min_version = "4.6.0"
    required_settings = ["oxidized_url", "oxidized_token"]
    default_settings = {
        "zabbix_server_name": "",
        "accepted_oxidized_models": [],
        "accepted_oxidized_groups": [],
        "request_timeout": 30,
        "verify_tls": True,
        "snmp_community": "",
        "snmp_timeout": 5,
        "sync_interface_addresses": False,
    }

    def ready(self):
        super().ready()
        # Import JobRunner classes so that NetBox discovers plugin Jobs.
        # Signals intentionally contain no reload orchestration until phase 6.
        from . import jobs, signals  # noqa: F401


config = OxidizedSyncConfig
