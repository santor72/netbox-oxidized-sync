"""Minimal NetBox configuration for the plugin test suite and CI."""

import os

ALLOWED_HOSTS = ["*"]
DEVELOPER = True
DATABASES = {
    "default": {
        "NAME": os.getenv("NETBOX_DATABASE", "netbox"),
        "USER": os.getenv("NETBOX_DATABASE_USER", "netbox"),
        "PASSWORD": os.getenv("NETBOX_DATABASE_PASSWORD", "netbox"),
        "HOST": os.getenv("NETBOX_DATABASE_HOST", "localhost"),
        "PORT": int(os.getenv("NETBOX_DATABASE_PORT", "5432")),
        "CONN_MAX_AGE": 0,
        "TEST": {"NAME": os.getenv("NETBOX_TEST_DATABASE", "test_netbox_oxidized_sync")},
    }
}
REDIS = {
    "tasks": {"HOST": os.getenv("NETBOX_REDIS_HOST", "localhost"), "PORT": 6379, "DATABASE": 0},
    "caching": {"HOST": os.getenv("NETBOX_REDIS_HOST", "localhost"), "PORT": 6379, "DATABASE": 1},
}
RQ = {"COMMIT_MODE": "auto"}
SECRET_KEY = "test-only-secret-key-with-more-than-fifty-characters-1234567890"
API_TOKEN_PEPPERS = {1: "TEST-VALUE-DO-NOT-USE-TEST-VALUE-DO-NOT-USE-TEST-VALUE-DO-NOT-USE"}
DEFAULT_PERMISSIONS = {}
PLUGINS = ["netbox_oxidized_sync"]
PLUGINS_CONFIG = {
    "netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
    }
}
