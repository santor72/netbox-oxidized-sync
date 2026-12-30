from unittest.mock import Mock

from dcim.models import Device, DeviceRole, DeviceType, Interface, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from ipam.models import IPAddress

from netbox_oxidized_sync.choices import AddressConflictKindChoices, AddressObservationStatusChoices
from netbox_oxidized_sync.ip_sync import apply_address_conflict, sync_device_addresses
from netbox_oxidized_sync.models import AddressConflict, AddressObservation
from netbox_oxidized_sync.services import DiscoveryService, IntegrationError, OxidizedNode

ZTE_CONFIG = """
interface mng1
  ip address 192.0.2.10 255.255.255.0
!
interface vlan 20
  ip address 192.0.2.20 255.255.255.0
!
ip route 0.0.0.0 0.0.0.0 192.0.2.1
"""


class AddressSyncTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte-ip-sync")
        cls.device_type = DeviceType.objects.create(
            manufacturer=manufacturer, model="C320", slug="zte-zxa10-c320",
        )
        cls.site = Site.objects.create(name="IP sync site", slug="ip-sync-site")
        cls.role = DeviceRole.objects.create(name="OLT", slug="olt-ip-sync")
        cls.device = Device.objects.create(
            name="OLT-IP-1", device_type=cls.device_type, role=cls.role, site=cls.site,
        )
        cls.other = Device.objects.create(
            name="OLT-IP-2", device_type=cls.device_type, role=cls.role, site=cls.site,
        )

    def test_preview_records_observation_without_creating_ip(self):
        warnings = sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        self.assertEqual(warnings, [])
        self.assertEqual(AddressObservation.objects.filter(device=self.device).count(), 2)
        self.assertFalse(IPAddress.objects.filter(address="192.0.2.10/24").exists())
        self.assertEqual(
            set(AddressObservation.objects.values_list("status", flat=True)),
            {AddressObservationStatusChoices.PENDING},
        )

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_apply_creates_logical_interfaces_and_is_idempotent(self):
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        self.assertEqual(IPAddress.objects.filter(address__in=["192.0.2.10/24", "192.0.2.20/24"]).count(), 2)
        self.assertTrue(Interface.objects.filter(device=self.device, name="mng1").exists())
        self.assertTrue(Interface.objects.filter(device=self.device, name="vlan20").exists())
        self.assertFalse(Interface.objects.filter(device=self.device, name="GigabitEthernet0/0/1").exists())
        observation = AddressObservation.objects.get(device=self.device, host="192.0.2.10")
        self.assertEqual(observation.status, AddressObservationStatusChoices.APPLIED)
        self.assertTrue(observation.ip_address.tags.filter(slug="oxidized-config").exists())
        self.device.refresh_from_db()
        self.assertIsNone(self.device.primary_ip4_id)

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_duplicate_assignment_opens_conflict_without_moving_ip(self):
        interface = Interface.objects.create(device=self.other, name="mng1", type="virtual")
        ip = IPAddress.objects.create(address="192.0.2.10/24")
        ip.assigned_object = interface
        ip.save()
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        conflict = AddressConflict.objects.get(kind=AddressConflictKindChoices.DUPLICATE)
        ip.refresh_from_db()
        self.assertEqual(ip.assigned_object, interface)
        self.assertEqual(conflict.owner, self.other)
        self.assertIsNone(conflict.resolved_at)

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_vanished_address_is_queued_and_not_deleted(self):
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        reduced = ZTE_CONFIG.replace("interface vlan 20\n  ip address 192.0.2.20 255.255.255.0\n!\n", "")
        sync_device_addresses(self.device, reduced, self.device.created)
        observation = AddressObservation.objects.get(device=self.device, host="192.0.2.20")
        self.assertEqual(observation.status, AddressObservationStatusChoices.STALE)
        self.assertTrue(IPAddress.objects.filter(pk=observation.ip_address_id).exists())
        self.assertTrue(
            AddressConflict.objects.filter(
                observation=observation, kind=AddressConflictKindChoices.VANISHED, resolved_at__isnull=True,
            ).exists()
        )

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_primary_ip_mismatch_is_not_changed(self):
        interface = Interface.objects.create(device=self.device, name="mgmt0", type="virtual", mgmt_only=True)
        ip = IPAddress.objects.create(address="192.0.2.10/32")
        ip.assigned_object = interface
        ip.save()
        self.device.primary_ip4 = ip
        self.device.save()
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        ip.refresh_from_db()
        self.device.refresh_from_db()
        self.assertEqual(str(ip.address), "192.0.2.10/32")
        self.assertEqual(ip.assigned_object, interface)
        self.assertEqual(self.device.primary_ip4_id, ip.pk)
        self.assertTrue(AddressConflict.objects.filter(kind=AddressConflictKindChoices.PRIMARY_IP).exists())

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_missing_physical_interface_opens_conflict(self):
        manufacturer = Manufacturer.objects.create(name="Huawei", slug="huawei-ip-sync")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer, model="S5320", slug="huawei-s5320-28x-si-ac",
        )
        device = Device.objects.create(name="SW-IP-1", device_type=device_type, role=self.role, site=self.site)
        configuration = """
interface GigabitEthernet0/0/1
 ip address 192.0.2.30 255.255.255.0
#
"""
        sync_device_addresses(device, configuration, device.created)
        self.assertFalse(Interface.objects.filter(device=device, name="GigabitEthernet0/0/1").exists())
        self.assertTrue(AddressConflict.objects.filter(kind=AddressConflictKindChoices.MISSING_INTERFACE).exists())
        self.assertFalse(IPAddress.objects.filter(address="192.0.2.30/24").exists())

    def test_failed_fetch_does_not_mark_addresses_stale(self):
        sync_device_addresses(self.device, ZTE_CONFIG, self.device.created)
        oxidized = Mock()
        oxidized.fetch_configuration.side_effect = IntegrationError("Oxidized unavailable")
        service = DiscoveryService(oxidized=oxidized, zabbix=Mock(), snmp=Mock())
        service.zabbix.resolve.return_value = {}
        service.snmp.resolve.return_value = {}
        service.process_node(OxidizedNode(name=self.device.name, ip=None))
        self.assertFalse(AddressObservation.objects.filter(status=AddressObservationStatusChoices.STALE).exists())
        self.assertEqual(AddressObservation.objects.filter(device=self.device).count(), 2)

    @override_settings(PLUGINS_CONFIG={"netbox_oxidized_sync": {
        "oxidized_url": "https://oxidized.test",
        "oxidized_token": "test-token",
        "sync_interface_addresses": True,
    }})
    def test_apply_locks_conflict_with_nullable_ip(self):
        manufacturer = Manufacturer.objects.create(name="Huawei lock", slug="huawei-ip-lock")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer, model="S5320 lock", slug="huawei-s5320-lock",
        )
        device = Device.objects.create(name="SW-IP-LOCK", device_type=device_type, role=self.role, site=self.site)
        configuration = """
interface GigabitEthernet0/0/1
 ip address 192.0.2.40 255.255.255.0
#
"""
        sync_device_addresses(device, configuration, device.created)
        conflict = AddressConflict.objects.get(kind=AddressConflictKindChoices.MISSING_INTERFACE)
        self.assertIsNone(conflict.ip_address_id)
        user = get_user_model().objects.create_user(username="address-conflict-operator")

        with self.assertRaises(ValidationError):
            apply_address_conflict(conflict, user)

        conflict.refresh_from_db()
        self.assertIsNone(conflict.resolved_at)
