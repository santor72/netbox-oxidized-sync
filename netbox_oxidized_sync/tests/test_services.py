import sys
from types import ModuleType
from unittest.mock import Mock, patch

import requests
from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.test import TestCase, TransactionTestCase, override_settings
from ipam.models import IPAddress
from netbox_device_identification.models import SysObjectIDMapping

from netbox_oxidized_sync.choices import CandidateStatusChoices
from netbox_oxidized_sync.filtersets import DiscoveryCandidateFilterSet
from netbox_oxidized_sync.models import DeviceAlias, DiscoveryCandidate, OxidizedBinding
from netbox_oxidized_sync.services import (
    DiscoveryService,
    IdentityMatch,
    IntegrationError,
    OxidizedClient,
    OxidizedNode,
    ZabbixResolver,
    merge_candidate,
    onboard_candidate,
    reject_candidate,
)


class StubResolver:
    def __init__(self, result=None):
        self.result = result or {}

    def resolve(self, *args, **kwargs):
        return self.result


class FailingResolver:
    def resolve(self, *args, **kwargs):
        raise IntegrationError("Source is unavailable")


class DiscoveryServiceTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte")
        cls.device_type = DeviceType.objects.create(manufacturer=manufacturer, model="C320", slug="zte-c320")
        cls.site = Site.objects.create(name="Test site", slug="test-site")
        cls.role = DeviceRole.objects.create(name="OLT", slug="olt")
        cls.mapping = SysObjectIDMapping.objects.create(
            oid="1.3.6.1.4.1.3902",
            match_type=SysObjectIDMapping.MatchType.PREFIX,
            manufacturer=manufacturer,
            device_type=cls.device_type,
        )

    def _service(self, zabbix=None, snmp=None):
        return DiscoveryService(oxidized=object(), zabbix=StubResolver(zabbix), snmp=StubResolver(snmp))

    def test_unique_primary_ip_creates_binding_and_enrichment_aliases(self):
        ip = IPAddress.objects.create(address="192.0.2.10/32")
        device = Device.objects.create(
            name="OLT-01",
            site=self.site,
            role=self.role,
            device_type=self.device_type,
            primary_ip4=ip,
        )
        outcome, binding = self._service(
            zabbix={
                "sys_object_id": "1.3.6.1.4.1.3902.1082",
                "sys_name": "OLT-SNMP-01",
                "zabbix_host": "zbx-olt-01",
            }
        ).process_node(
            OxidizedNode(name="external-name", ip="192.0.2.10", group="gpon")
        )

        self.assertEqual(outcome, "bound")
        self.assertEqual(binding.device, device)
        self.assertFalse(DiscoveryCandidate.objects.exists())
        self.assertEqual(OxidizedBinding.objects.get().node_name, "external-name")
        self.assertSetEqual(
            set(DeviceAlias.objects.filter(device=device).values_list("source", "value")),
            {
                (DeviceAlias.Source.OXIDIZED, "external-name"),
                (DeviceAlias.Source.ZABBIX_HOST, "zbx-olt-01"),
                (DeviceAlias.Source.ZABBIX_SYSNAME, "OLT-SNMP-01"),
            },
        )

    def test_binding_survives_enrichment_failure(self):
        ip = IPAddress.objects.create(address="192.0.2.12/32")
        device = Device.objects.create(
            name="OLT-02",
            site=self.site,
            role=self.role,
            device_type=self.device_type,
            primary_ip4=ip,
        )
        service = DiscoveryService(oxidized=object(), zabbix=FailingResolver(), snmp=FailingResolver())

        outcome, binding = service.process_node(OxidizedNode(name="external-02", ip="192.0.2.12", group="gpon"))

        self.assertEqual(outcome, "bound")
        self.assertEqual(binding.device, device)
        self.assertIn("Source is unavailable", binding.last_error)
        self.assertTrue(
            DeviceAlias.objects.filter(
                device=device,
                source=DeviceAlias.Source.OXIDIZED,
                value="external-02",
            ).exists()
        )

    def test_discovery_resolves_previous_candidate_for_existing_binding(self):
        device = Device.objects.create(name="OLT-01", site=self.site, role=self.role, device_type=self.device_type)
        candidate = DiscoveryCandidate.objects.create(
            node_name="external-name",
            group="gpon",
            status=CandidateStatusChoices.CONFLICT,
            conflict_reason="Previous discovery failure",
            evidence={"errors": ["Previous discovery failure"], "enrichment": {"sys_name": "OLT-01"}},
        )
        other_group = DiscoveryCandidate.objects.create(node_name="external-name", group="other")
        existing_binding = OxidizedBinding.objects.create(device=device, node_name=candidate.node_name, group="gpon")
        node = OxidizedNode(name=candidate.node_name, ip="192.0.2.10", group="gpon", model="zteolt")
        service = self._service()

        for _ in range(2):
            outcome, binding = service.process_node(node)
            self.assertEqual(outcome, "bound")
            self.assertEqual(binding.pk, existing_binding.pk)

        candidate.refresh_from_db()
        other_group.refresh_from_db()
        self.assertEqual(candidate.status, CandidateStatusChoices.ACCEPTED)
        self.assertEqual(candidate.matched_device, device)
        self.assertEqual(candidate.accepted_device, device)
        self.assertEqual(candidate.last_seen, binding.last_seen)
        self.assertEqual(candidate.conflict_reason, "")
        self.assertEqual(candidate.evidence, {"enrichment": {"sys_name": "OLT-01"}})
        self.assertEqual(other_group.status, CandidateStatusChoices.NEW)

    def test_binding_survives_enrichment_alias_conflict(self):
        ip = IPAddress.objects.create(address="192.0.2.13/32")
        device = Device.objects.create(
            name="OLT-03",
            site=self.site,
            role=self.role,
            device_type=self.device_type,
            primary_ip4=ip,
        )
        other_device = Device.objects.create(
            name="OLT-04",
            site=self.site,
            role=self.role,
            device_type=self.device_type,
        )
        DeviceAlias.objects.create(
            device=other_device,
            source=DeviceAlias.Source.ZABBIX_HOST,
            value="zbx-olt-conflict",
        )

        outcome, binding = self._service(zabbix={"zabbix_host": "zbx-olt-conflict"}).process_node(
            OxidizedNode(name="external-03", ip="192.0.2.13", group="gpon")
        )

        self.assertEqual(outcome, "bound")
        self.assertEqual(binding.device, device)
        self.assertIn("already assigned", binding.last_error)

    def test_unknown_node_creates_enriched_candidate_not_device(self):
        initial_devices = Device.objects.count()
        outcome, candidate = self._service(
            zabbix={
                "sys_object_id": "1.3.6.1.4.1.3902.1082",
                "sys_name": "OLT-CANDIDATE",
                "zabbix_host": "zbx-olt-candidate",
            }
        ).process_node(OxidizedNode(name="oxidized-olt", ip="192.0.2.20", group="gpon", model="zteolt"))

        self.assertEqual(outcome, "candidate")
        self.assertEqual(Device.objects.count(), initial_devices)
        self.assertEqual(candidate.status, CandidateStatusChoices.READY)
        self.assertEqual(candidate.device_type, self.device_type)
        self.assertEqual(candidate.zabbix_host, "zbx-olt-candidate")

    def test_zabbix_miss_uses_snmp_fallback(self):
        outcome, candidate = self._service(
            zabbix={"sys_name": "OLT-CANDIDATE"},
            snmp={"sys_object_id": "1.3.6.1.4.1.3902.1082", "sys_descr": "OLT"},
        ).process_node(OxidizedNode(name="oxidized-olt", ip="192.0.2.20", group="gpon"))

        self.assertEqual(outcome, "candidate")
        self.assertEqual(candidate.status, CandidateStatusChoices.READY)
        self.assertEqual(candidate.sys_object_id, "1.3.6.1.4.1.3902.1082")

    def test_existing_binding_takes_precedence_over_name(self):
        first = Device.objects.create(name="OLT-A", site=self.site, role=self.role, device_type=self.device_type)
        second = Device.objects.create(name="same-node", site=self.site, role=self.role, device_type=self.device_type)
        OxidizedBinding.objects.create(device=first, node_name="same-node", group="gpon")

        _, binding = self._service().process_node(OxidizedNode(name="same-node", ip=None, group="gpon"))

        self.assertEqual(binding.device, first)
        self.assertNotEqual(binding.device, second)

    def test_typed_alias_takes_precedence_over_device_name(self):
        aliased = Device.objects.create(name="OLT-A", site=self.site, role=self.role, device_type=self.device_type)
        Device.objects.create(name="external-node", site=self.site, role=self.role, device_type=self.device_type)
        DeviceAlias.objects.create(
            device=aliased,
            source=DeviceAlias.Source.OXIDIZED,
            value="external-node",
            external_group="gpon",
        )

        _, binding = self._service().process_node(OxidizedNode(name="external-node", ip=None, group="gpon"))

        self.assertEqual(binding.device, aliased)

    def test_oob_ip_creates_binding_not_candidate(self):
        ip = IPAddress.objects.create(address="192.0.2.11/32")
        device = Device.objects.create(
            name="OLT-OOB",
            site=self.site,
            role=self.role,
            device_type=self.device_type,
            oob_ip=ip,
        )

        outcome, binding = self._service().process_node(OxidizedNode(name="other", ip="192.0.2.11", group="gpon"))

        self.assertEqual(outcome, "bound")
        self.assertEqual(binding.device, device)

    def test_repeated_discovery_is_idempotent(self):
        node = OxidizedNode(name="unknown", ip="192.0.2.77", group="gpon")
        service = self._service()
        service.process_node(node)
        service.process_node(node)

        self.assertEqual(DiscoveryCandidate.objects.filter(node_name="unknown", group="gpon").count(), 1)

    def test_onboarding_creates_assigned_management_ip_and_binding(self):
        candidate = DiscoveryCandidate.objects.create(
            node_name="new-olt",
            group="gpon",
            node_ip="192.0.2.90",
            device_type=self.device_type,
        )

        device = onboard_candidate(
            candidate=candidate,
            site=self.site,
            role=self.role,
            name="OLT-NEW",
            device_type=self.device_type,
            address="192.0.2.90/32",
        )

        device.refresh_from_db()
        candidate.refresh_from_db()
        self.assertEqual(candidate.status, CandidateStatusChoices.ACCEPTED)
        self.assertEqual(candidate.accepted_device, device)
        self.assertEqual(str(device.primary_ip4.address).split("/", 1)[0], "192.0.2.90")
        self.assertEqual(device.primary_ip4.assigned_object.device, device)
        self.assertTrue(OxidizedBinding.objects.filter(device=device, node_name="new-olt").exists())

    def test_candidate_can_be_merged_with_existing_device(self):
        device = Device.objects.create(
            name="OLT-EXISTING", site=self.site, role=self.role, device_type=self.device_type
        )
        candidate = DiscoveryCandidate.objects.create(node_name="new-olt", group="gpon")

        merged = merge_candidate(candidate=candidate, device=device)

        candidate.refresh_from_db()
        self.assertEqual(merged, device)
        self.assertEqual(candidate.accepted_device, device)
        self.assertEqual(candidate.status, CandidateStatusChoices.ACCEPTED)
        self.assertTrue(DeviceAlias.objects.filter(device=device, source=DeviceAlias.Source.OXIDIZED).exists())

    def test_candidate_can_be_rejected(self):
        candidate = DiscoveryCandidate.objects.create(node_name="not-managed", group="gpon")

        reject_candidate(candidate)
        self._service().process_node(OxidizedNode(name="not-managed", ip="192.0.2.91", group="gpon"))

        candidate.refresh_from_db()
        self.assertEqual(candidate.status, CandidateStatusChoices.REJECTED)

    def test_candidate_error_filter_includes_conflicts(self):
        conflict = DiscoveryCandidate.objects.create(node_name="conflict", conflict_reason="Duplicate identity")
        DiscoveryCandidate.objects.create(node_name="clean")

        queryset = DiscoveryCandidateFilterSet({"has_error": "true"}, DiscoveryCandidate.objects.all()).qs

        self.assertEqual(list(queryset), [conflict])

    def test_discovery_conflict_does_not_stop_remaining_nodes(self):
        class StubOxidized:
            def nodes(self):
                return [
                    OxidizedNode(name="ambiguous", ip=None, group="gpon"),
                    OxidizedNode(name="new-node", ip=None, group="gpon"),
                ]

        service = DiscoveryService(oxidized=StubOxidized(), zabbix=StubResolver(), snmp=StubResolver())
        service.identity = Mock()
        service.identity.resolve.side_effect = [
            IdentityMatch(conflict="Multiple matching Devices."),
            IdentityMatch(),
        ]
        totals = service.run()

        self.assertEqual(totals["candidate"], 1)
        self.assertEqual(totals["conflict"], 1)


@override_settings(
    PLUGINS_CONFIG={
        "netbox_oxidized_sync": {
            "oxidized_url": "https://oxidized.example",
            "oxidized_token": "token",
            "accepted_oxidized_models": ["zteolt"],
            "accepted_oxidized_groups": ["gpon"],
        }
    }
)
class ExternalServiceTestCase(TestCase):
    @patch("netbox_oxidized_sync.services.requests.get")
    def test_oxidized_nodes_filters_and_parses_response(self, get):
        response = Mock()
        response.json.return_value = [
            {"name": "OLT-1", "ip": "192.0.2.1", "model": "zteolt", "group": "gpon"},
            {"name": "OLT-2", "ip": "bad-ip", "model": "zteolt", "group": "gpon"},
            {"name": "OLT-3", "ip": "192.0.2.3", "model": "other", "group": "gpon"},
        ]
        get.return_value = response

        nodes = OxidizedClient().nodes()

        self.assertEqual(
            nodes,
            [
                OxidizedNode(name="OLT-1", ip="192.0.2.1", group="gpon", model="zteolt"),
                OxidizedNode(name="OLT-2", ip=None, group="gpon", model="zteolt"),
            ],
        )
        get.assert_called_once_with(
            "https://oxidized.example/nodes.json",
            headers={"Authorization": "Token token", "Accept": "application/json"},
            timeout=30,
            verify=True,
        )

    @patch("netbox_oxidized_sync.services.requests.get", side_effect=requests.RequestException("offline"))
    def test_oxidized_http_failure_is_isolated_error(self, get):
        with self.assertRaises(IntegrationError):
            OxidizedClient().nodes()

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {"zabbix_server_name": ""}})
    def test_zabbix_is_skipped_when_no_server_is_configured(self):
        self.assertEqual(ZabbixResolver().resolve(ip="192.0.2.1", names=["olt"]), {})

    def test_zabbix_resolver_reuses_nbxsync_server_and_connection(self):
        server = object()
        api = Mock()
        api.hostinterface.get.return_value = [{"hostid": "1", "ip": "192.0.2.1"}]
        api.host.get.side_effect = [
            [{"hostid": "1", "host": "zbx-olt"}],
            [],
        ]
        api.item.get.return_value = [
            {"key_": "system.objectid", "lastvalue": "1.3.6.1.4.1.3902"},
            {"key_": "system.name", "lastvalue": "OLT-01"},
        ]
        connection = Mock()
        connection.__enter__ = Mock(return_value=api)
        connection.__exit__ = Mock(return_value=False)

        fake_models = ModuleType("nbxsync.models")
        fake_models.ZabbixServer = Mock()
        fake_models.ZabbixServer.objects.filter.return_value.first.return_value = server
        fake_utils = ModuleType("nbxsync.utils")
        fake_utils.ZabbixConnection = Mock(return_value=connection)
        fake_nbxsync = ModuleType("nbxsync")
        fake_nbxsync.__path__ = []

        with patch.dict(
            sys.modules,
            {"nbxsync": fake_nbxsync, "nbxsync.models": fake_models, "nbxsync.utils": fake_utils},
        ):
            with patch("netbox_oxidized_sync.services.get_plugin_config", return_value="Main Zabbix"):
                result = ZabbixResolver().resolve(ip="192.0.2.1", names=["olt"])

        self.assertEqual(
            result,
            {
                "zabbix_host": "zbx-olt",
                "sys_object_id": "1.3.6.1.4.1.3902",
                "sys_name": "OLT-01",
            },
        )
        fake_utils.ZabbixConnection.assert_called_once_with(server)


class OnboardingTransactionTestCase(TransactionTestCase):
    """Ensure onboarding works in a real request transaction, not just TestCase's wrapper."""

    def test_onboarding_locks_candidate_and_creates_binding(self):
        manufacturer = Manufacturer.objects.create(
            name="ZTE onboarding transaction",
            slug="zte-onboarding-transaction",
        )
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="C320",
            slug="zte-c320-onboarding-transaction",
        )
        site = Site.objects.create(name="Onboarding site", slug="onboarding-site")
        role = DeviceRole.objects.create(name="OLT", slug="olt-onboarding-transaction")
        candidate = DiscoveryCandidate.objects.create(
            node_name="new-olt",
            group="gpon",
            device_type=device_type,
        )

        device = onboard_candidate(
            candidate=candidate,
            site=site,
            role=role,
            name="OLT-NEW",
            device_type=device_type,
        )

        candidate.refresh_from_db()
        self.assertEqual(candidate.accepted_device, device)
        self.assertTrue(OxidizedBinding.objects.filter(device=device, node_name="new-olt").exists())
