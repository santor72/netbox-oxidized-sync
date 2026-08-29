from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.db import IntegrityError
from django.test import TestCase

from netbox_oxidized_sync.models import (
    DeviceAlias,
    OxidizedBinding,
)


class OxidizedSyncModelTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="C320",
            slug="zte-c320",
        )
        site = Site.objects.create(name="Test site", slug="test-site")
        role = DeviceRole.objects.create(name="OLT", slug="olt")
        cls.device = Device.objects.create(
            name="OLT-TEST-01",
            site=site,
            role=role,
            device_type=device_type,
        )
        cls.other_device = Device.objects.create(
            name="OLT-TEST-02",
            site=site,
            role=role,
            device_type=device_type,
        )
        cls.manufacturer = manufacturer
        cls.device_type = device_type

    def test_alias_normalizes_whitespace_and_case(self):
        alias = DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.OXIDIZED,
            value="  OLT   Core  01 ",
        )
        self.assertEqual(alias.normalized_value, "olt core 01")

    def test_source_scoped_alias_must_be_unique(self):
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.ZABBIX_HOST,
            value="zbx-olt-01",
        )
        with self.assertRaises(IntegrityError):
            DeviceAlias.objects.create(
                device=self.other_device,
                source=DeviceAlias.Source.ZABBIX_HOST,
                value="ZBX-OLT-01",
            )

    def test_alias_can_exist_for_different_sources(self):
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.ZABBIX_HOST,
            value="OLT-01",
        )
        DeviceAlias.objects.create(
            device=self.other_device,
            source=DeviceAlias.Source.PPPOE_CIRCUIT_ID,
            value="OLT-01",
        )
        self.assertEqual(DeviceAlias.objects.count(), 2)

    def test_binding_name_and_group_must_be_unique(self):
        OxidizedBinding.objects.create(
            device=self.device,
            node_name="olt-core-01",
            group="gpon",
        )
        with self.assertRaises(IntegrityError):
            OxidizedBinding.objects.create(
                device=self.other_device,
                node_name="olt-core-01",
                group="gpon",
            )
