from utilities.choices import ChoiceSet


class AliasSourceChoices(ChoiceSet):
    KEY_OXIDIZED = "oxidized"
    KEY_ZABBIX_HOST = "zabbix_host"
    KEY_ZABBIX_SYSNAME = "zabbix_sysname"
    KEY_PPPOE_CIRCUIT_ID = "pppoe_circuit_id"
    KEY_MANUAL = "manual"

    # Short aliases follow the conventional ChoiceSet constant style.
    OXIDIZED = KEY_OXIDIZED
    ZABBIX_HOST = KEY_ZABBIX_HOST
    ZABBIX_SYSNAME = KEY_ZABBIX_SYSNAME
    PPPOE_CIRCUIT_ID = KEY_PPPOE_CIRCUIT_ID
    MANUAL = KEY_MANUAL

    CHOICES = (
        (KEY_OXIDIZED, "Oxidized"),
        (KEY_ZABBIX_HOST, "Zabbix host"),
        (KEY_ZABBIX_SYSNAME, "Zabbix sysName"),
        (KEY_PPPOE_CIRCUIT_ID, "PPPoE Circuit ID"),
        (KEY_MANUAL, "Manual"),
    )


class ManagedByChoices(ChoiceSet):
    MANUAL = "manual"
    DISCOVERY = "discovery"

    CHOICES = ((MANUAL, "Manual"), (DISCOVERY, "Discovery"))


class CandidateStatusChoices(ChoiceSet):
    NEW = "new"
    ENRICHED = "enriched"
    READY = "ready_for_review"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"
    CONFLICT = "conflict"

    CHOICES = (
        (NEW, "New"),
        (ENRICHED, "Enriched"),
        (READY, "Ready for review"),
        (ACCEPTED, "Accepted"),
        (REJECTED, "Rejected"),
        (STALE, "Stale"),
        (CONFLICT, "Conflict"),
    )


class DiscoverySourceChoices(ChoiceSet):
    OXIDIZED = "oxidized"

    CHOICES = ((OXIDIZED, "Oxidized"),)


class MappingMatchTypeChoices(ChoiceSet):
    EXACT = "exact"
    PREFIX = "prefix"

    CHOICES = ((EXACT, "Exact"), (PREFIX, "Prefix"))


class SyncDirectionChoices(ChoiceSet):
    DISCOVERY = "discovery"
    EXPORT = "export"
    RELOAD = "reload"
    ADDRESSES = "addresses"

    CHOICES = (
        (DISCOVERY, "Discovery"),
        (EXPORT, "Export"),
        (RELOAD, "Reload"),
        (ADDRESSES, "Interface addresses"),
    )


class AddressObservationStatusChoices(ChoiceSet):
    PENDING = "pending"
    APPLIED = "applied"
    CONFLICT = "conflict"
    STALE = "stale"
    IGNORED = "ignored"

    CHOICES = (
        (PENDING, "Pending"),
        (APPLIED, "Applied"),
        (CONFLICT, "Conflict"),
        (STALE, "Stale"),
        (IGNORED, "Ignored"),
    )


class AddressConflictKindChoices(ChoiceSet):
    DUPLICATE = "duplicate"
    MASK = "mask"
    INTERFACE = "interface"
    MISSING_INTERFACE = "missing_interface"
    MISSING_VRF = "missing_vrf"
    VANISHED = "vanished"
    PRIMARY_IP = "primary_ip"
    MANUAL = "manual"

    CHOICES = (
        (DUPLICATE, "Duplicate"),
        (MASK, "Mask mismatch"),
        (INTERFACE, "Interface mismatch"),
        (MISSING_INTERFACE, "Missing interface"),
        (MISSING_VRF, "Missing VRF"),
        (VANISHED, "Vanished from configuration"),
        (PRIMARY_IP, "Primary IP"),
        (MANUAL, "Manual record"),
    )


class SyncStatusChoices(ChoiceSet):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"

    CHOICES = ((RUNNING, "Running"), (COMPLETED, "Completed"), (FAILED, "Failed"))
