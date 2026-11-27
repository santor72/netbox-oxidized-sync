from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase as DatabaseTestCase
from django.urls import reverse

from netbox_oxidized_sync.choices import ManagedByChoices
from netbox_oxidized_sync.models import AliasConflict, DeviceAlias
from netbox_oxidized_sync.pppoe import extract_aliases
from netbox_oxidized_sync.services import DiscoveryService, IntegrationError, OxidizedNode


class CircuitIdTests(TestCase):
    def test_preview_saved_file_without_oxidized(self):
        output = StringIO()
        config = Path(__file__).parent / "fixtures" / "cdata_pppoe.cfg"
        with patch("netbox_oxidized_sync.management.commands.preview_pppoe_aliases.DiscoveryService") as service:
            call_command(
                "preview_pppoe_aliases", str(config),
                model="c-data-fd1204s-r2-dap", olt_mac="00:11:22:33:44:55", stdout=output,
            )
        service.assert_not_called()
        self.assertIn("00:11:22:33:44:55", output.getvalue())

    def test_zte_uses_selected_name_and_enabled_vport(self):
        config = """hostname OLT-OLD
port-identification access-node-id-type access-node-name
port-identification access-node-name ACCESS-01
pppoe-intermediate-agent enable
interface gpon-onu_1/1/1:1
 port-identification format dsl-forum-pon vport 1
 pppoe-intermediate-agent enable vport 1
!
"""
        for slug in ("zte-c300", "zte-zxa10-c320"):
            with self.subTest(slug=slug):
                self.assertEqual(list(extract_aliases(slug, config).aliases), ["ACCESS-01"])
                wrong_port = config.replace("enable vport 1", "enable vport 2")
                self.assertFalse(extract_aliases(slug, wrong_port).aliases)

    def test_c320_named_profile_with_access_node_id(self):
        config = """port-identification access-node-id-type access-node-name
port-identification access-node-name ACCESS-03
pppoe-intermediate-agent vlan 100 enable
port-identification format-profile PPPOE
 port-identification add variable access-node-id index 2
!
interface gpon-onu_1/1/1:1
 port-identification format PPPOE vport 1-2
 pppoe-intermediate-agent enable vport 1
!
"""
        self.assertEqual(list(extract_aliases("zte-zxa10-c320", config).aliases), ["ACCESS-03"])
        no_identity = config.replace("add variable access-node-id", "add variable port")
        self.assertFalse(extract_aliases("zte-zxa10-c320", no_identity).aliases)

    def test_c620_uses_bound_profile(self):
        config = """hostname ACCESS-02
port-identification access-node-id-type hostname
port-identification operator-profile active
 port-identification format pon DSL-FORUM-PON
 pppoe-intermediate-agent enable
exit
pppoe-intermediate-agent vlan 200
port-identification operator-profile global active
"""
        self.assertEqual(list(extract_aliases("zte-zxa10-c620", config).aliases), ["ACCESS-02"])
        self.assertFalse(extract_aliases("zte-zxa10-c620", config.replace("global active", "global other")).aliases)

    def test_dlink_port_override(self):
        config = """config pppoe circuit_id_insertion state enable
config pppoe circuit_id_insertion ports 1-4 circuit_id udf "ACCESS 01" state enable
config pppoe circuit_id_insertion ports 1-3 state disable
config pppoe circuit_id_insertion ports 4 circuit_id udf ACCESS-02
"""
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", config).aliases), ["ACCESS-02"])

    def test_dlink_all_ports_applies_to_explicit_ports_without_port_count(self):
        config = """config pppoe circuit_id_insertion state enable
config pppoe circuit_id_insertion ports all state disable
config pppoe circuit_id_insertion ports 1 state enable
config pppoe circuit_id_insertion ports all circuit_id udf ACCESS-01
config pppoe circuit_id_insertion ports 2 circuit_id udf ACCESS-02
"""
        result = extract_aliases("d-link-des-1210-26-me", config)
        self.assertEqual(list(result.aliases), ["ACCESS-01"])
        self.assertFalse(result.warning)

    def test_dlink_all_ports_override_does_not_guess_unlisted_ports(self):
        config = """config pppoe circuit_id_insertion state enable
config pppoe circuit_id_insertion ports all circuit_id udf ACCESS-01 state enable
config pppoe circuit_id_insertion ports 1 state disable
"""
        result = extract_aliases("d-link-des-1210-26-me", config)
        self.assertFalse(result.aliases)
        self.assertTrue(result.warning)
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", config, port_count=2).aliases), ["ACCESS-01"])
        all_ports_config = config.rsplit("\n", 2)[0]
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", all_ports_config).aliases), ["ACCESS-01"])

    def test_cdata_requires_olt_mac(self):
        config = "pppoe agent enable\npppoe agent format type4"
        self.assertTrue(extract_aliases("c-data-fd1204s-r2-dap", config).warning)
        result = extract_aliases("c-data-fd1204s-r2-dap", config, olt_mac="00:11:22:33:44:55")
        self.assertEqual(list(result.aliases), ["00:11:22:33:44:55"])

    def test_bdcom_reports_unresolved_format(self):
        result = extract_aliases("bdcom-p3310c", "hostname OLT\npppoe intermediate-agent")
        self.assertFalse(result.aliases)
        self.assertTrue(result.warning)


class CircuitIdSyncTests(DatabaseTestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="D-Link", slug="d-link")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer, model="DES-1210-26/ME", slug="d-link-des-1210-26-me",
        )
        role = DeviceRole.objects.create(name="Access", slug="access")
        site = Site.objects.create(name="Test site", slug="test-site")
        cls.old = Device.objects.create(name="Switch A", device_type=device_type, role=role, site=site)
        cls.new = Device.objects.create(name="Switch B", device_type=device_type, role=role, site=site)
        cls.operator = get_user_model().objects.create_superuser(username="operator")

    def setUp(self):
        self.oxidized = Mock()
        self.oxidized.fetch_configuration.return_value = (
            "config pppoe circuit_id_insertion state enable\n"
            "config pppoe circuit_id_insertion ports 1 circuit_id udf ACCESS-01 state enable"
        )
        self.service = DiscoveryService(oxidized=self.oxidized, zabbix=Mock(), snmp=Mock())
        self.service.zabbix.resolve.return_value = {"sys_object_id": "1.3.6.1"}

    def test_repeated_discovery_and_operator_transfer(self):
        old = OxidizedNode(name=self.old.name, ip=None)
        new = OxidizedNode(name=self.new.name, ip=None)
        self.service.process_node(old)
        self.service.process_node(old)
        self.service.process_node(new)
        self.service.process_node(new)
        self.assertEqual(self.oxidized.fetch_configuration.call_count, 4)

        alias = DeviceAlias.objects.get(source=DeviceAlias.Source.PPPOE_CIRCUIT_ID)
        self.assertEqual(alias.device, self.old)
        self.assertTrue(alias.tags.filter(slug="oxidized-config").exists())
        conflict = AliasConflict.objects.get()
        self.assertEqual(conflict.observed_device, self.new)

        self.client.force_login(self.operator)
        page = self.client.get(reverse("plugins:netbox_oxidized_sync:aliasconflict_list"))
        self.assertContains(page, "Alias conflicts (1)")
        self.assertContains(page, "Transfer to Switch B")
        response = self.client.post(reverse("plugins:netbox_oxidized_sync:aliasconflict_transfer", args=[conflict.pk]))
        self.assertEqual(response.status_code, 302)
        alias.refresh_from_db()
        conflict.refresh_from_db()
        self.assertEqual(alias.device, self.new)
        self.assertEqual(conflict.resolved_by, self.operator)
        self.assertIsNotNone(conflict.resolved_at)

    def test_failed_fetch_preserves_previous_alias(self):
        node = OxidizedNode(name=self.old.name, ip=None)
        self.service.process_node(node)
        alias = DeviceAlias.objects.get(source=DeviceAlias.Source.PPPOE_CIRCUIT_ID)
        original_seen = alias.last_seen
        self.oxidized.fetch_configuration.side_effect = IntegrationError("Oxidized unavailable")
        status, binding = self.service.process_node(node)
        self.assertEqual(status, "bound")
        self.assertIn("Oxidized unavailable", binding.last_error)
        alias.refresh_from_db()
        self.assertEqual(alias.last_seen, original_seen)

    def test_discovery_preserves_manual_and_previously_observed_aliases(self):
        manual = DeviceAlias.objects.create(
            device=self.old, source=DeviceAlias.Source.PPPOE_CIRCUIT_ID, value="access-01",
            is_primary=True, managed_by=ManagedByChoices.MANUAL,
        )
        node = OxidizedNode(name=self.old.name, ip=None)
        self.oxidized.fetch_configuration.return_value += (
            "\nconfig pppoe circuit_id_insertion ports 2 circuit_id udf ACCESS-02 state enable"
        )
        self.service.process_node(node)
        previous = DeviceAlias.objects.get(source=manual.source, value="ACCESS-02")
        previous_seen = previous.last_seen
        self.assertIsNotNone(previous_seen)

        self.oxidized.fetch_configuration.return_value = self.oxidized.fetch_configuration.return_value.replace(
            "ACCESS-02", "ACCESS-03",
        )
        self.service.process_node(node)
        self.service.process_node(node)

        manual.refresh_from_db()
        previous.refresh_from_db()
        self.assertEqual(manual.value, "access-01")
        self.assertTrue(manual.is_primary)
        self.assertIsNone(manual.last_seen)
        self.assertFalse(manual.tags.filter(slug="oxidized-config").exists())
        self.assertEqual(previous.last_seen, previous_seen)
        self.assertEqual(
            set(DeviceAlias.objects.filter(source=manual.source).values_list("value", flat=True)),
            {"access-01", "ACCESS-02", "ACCESS-03"},
        )

    def test_operator_closes_conflict_after_configuration_is_corrected(self):
        old = OxidizedNode(name=self.old.name, ip=None)
        new = OxidizedNode(name=self.new.name, ip=None)
        self.service.process_node(old)
        self.service.process_node(new)
        conflict = AliasConflict.objects.get()

        self.client.force_login(self.operator)
        page = self.client.get(reverse("plugins:netbox_oxidized_sync:aliasconflict_list"))
        self.assertContains(page, "Close after correction")
        duplicate_config = self.oxidized.fetch_configuration.return_value
        self.oxidized.fetch_configuration.return_value = duplicate_config.replace("ACCESS-01", "ACCESS-02")
        self.service.process_node(new)
        response = self.client.post(reverse("plugins:netbox_oxidized_sync:aliasconflict_close", args=[conflict.pk]))
        self.assertEqual(response.status_code, 302)
        conflict.refresh_from_db()
        self.assertEqual(conflict.alias.device, self.old)
        self.assertEqual(conflict.resolved_by, self.operator)
        self.assertIsNotNone(conflict.resolved_at)

        self.service.process_node(new)
        self.assertFalse(AliasConflict.objects.filter(resolved_at__isnull=True).exists())
        self.oxidized.fetch_configuration.return_value = duplicate_config
        self.service.process_node(new)
        self.assertEqual(AliasConflict.objects.get(resolved_at__isnull=True).observed_device, self.new)

    def test_preview_reports_alias_without_writing(self):
        self.oxidized.nodes.return_value = [OxidizedNode(name=self.old.name, ip=None)]
        output = StringIO()
        with patch("netbox_oxidized_sync.management.commands.preview_pppoe_aliases.DiscoveryService",
                   return_value=self.service):
            call_command("preview_pppoe_aliases", stdout=output)
        self.assertIn("ACCESS-01", output.getvalue())
        self.assertFalse(DeviceAlias.objects.exists())


class OxidizedConfigurationTests(TestCase):
    def test_bdcom_uses_hostname_token(self):
        config = """hostname OLT-ACCESS
pppoe intermediate-agent enable
pppoe intermediate-agent type self-defined circuit-id hostname port client-mac switch-mac
pppoe intermediate-agent delimiter colon
pppoe intermediate-agent format binary
interface EPON0/1
 pppoe intermediate-agent
!
"""
        self.assertEqual(list(extract_aliases("bdcom-p3310c", config).aliases), ["OLT-ACCESS"])
        disabled = config.replace("pppoe intermediate-agent enable", "no pppoe intermediate-agent")
        self.assertFalse(extract_aliases("bdcom-p3310c", disabled).aliases)

    def test_cdata_uses_cid_of_selected_named_profile(self):
        config = """sysname OLT-ACCESS
pppoe agent enable
pppoe agent format add ascii name "prod" cid "slot/ponid:onuid:hostname:onumac" rid "hostname"
pppoe agent format add ascii name "other" cid "slot/ponid:onuid" rid "hostname"
pppoe agent format "prod"
"""
        self.assertEqual(list(extract_aliases("c-data-fd1204s-r2-dap", config).aliases), ["OLT-ACCESS"])
        other = config.replace('format "prod"', 'format "other"')
        self.assertFalse(extract_aliases("c-data-fd1204s-r2-dap", other).aliases)

    def test_c620_uses_service_port_profile_and_vlan_list(self):
        config = """hostname OLT-MGMT
port-identification access-node-id-type access-node-name
port-identification access-node-name OLT-ACCESS
interface vport-1/1/1.1:1
  port-identification operator-profile service-port 1 POINT
!
port-identification format-profile PPPOE
  add variable standard access-node-id index 9
!
port-identification operator-profile POINT
  port-identification format pon PPPOE
  pppoe-intermediate-agent enable
!
pppoe-intermediate-agent vlan 1234,1415
"""
        self.assertEqual(list(extract_aliases("zte-zxa10-c620", config).aliases), ["OLT-ACCESS"])

    def test_dlink_stack_ports_and_state_first(self):
        config = """config ipif System ipaddress 192.0.2.33/24 vlan default
config pppoe circuit_id_insertion state enable
config pppoe circuit_id_insertion ports 1:1-1:24 state enable circuit_id ip
"""
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", config).aliases), ["192.0.2.33"])
        trailing_state = config.replace("state enable circuit_id ip", "circuit_id ip state enable")
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", trailing_state).aliases), ["192.0.2.33"])

    def test_dlink_combines_state_and_format_from_separate_commands(self):
        config = """config ipif System ipaddress 192.0.2.33/255.255.255.0
config pppoe circuit_id_insertion state enable
config pppoe circuit_id_insertion ports 1-24 state enable
config pppoe circuit_id_insertion ports 1-28  circuit_id ip
"""
        self.assertEqual(list(extract_aliases("d-link-des-1210-26-me", config).aliases), ["192.0.2.33"])
