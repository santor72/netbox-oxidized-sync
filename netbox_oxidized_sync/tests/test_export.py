from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from extras.models import Tag
from ipam.models import IPAddress
from netbox_device_identification.models import SysObjectIDMapping

from netbox_oxidized_sync.export import ExportValidationError, render_oxidized_device, render_oxidized_nodes
from netbox_oxidized_sync.models import DeviceAlias


class OxidizedExportTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte")
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model="C320", slug="zte-c320")
        site = Site.objects.create(name="Test site", slug="test-site")
        cls.role = DeviceRole.objects.create(name="OLT", slug="olt")
        cls.device = Device.objects.create(
            name="OLT-NETBOX",
            site=site,
            role=cls.role,
            device_type=device_type,
            primary_ip4=IPAddress.objects.create(address="192.0.2.50/32"),
        )
        SysObjectIDMapping.objects.create(
            oid="1.3.6.1.4.1.3902",
            match_type=SysObjectIDMapping.MatchType.PREFIX,
            manufacturer=manufacturer,
            device_type=device_type,
        )
        cls.tag = Tag.objects.create(name="oxidized-gpon", slug="oxidized-gpon")
        cls.model_tag = Tag.objects.create(name="oxidizedmodel-zteolt", slug="oxidizedmodel-zteolt")

    def test_tagged_role_renders_http_source_node(self):
        self.role.tags.add(self.tag)
        self.device.device_type.tags.add(self.model_tag)
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.KEY_OXIDIZED,
            value="olt-external",
            is_primary=True,
        )
        self.assertEqual(
            render_oxidized_nodes(),
            [
                {
                    "name": "olt-external",
                    "ip": "192.0.2.50",
                    "model": "zteolt",
                    "group": "gpon",
                }
            ],
        )

    def test_role_with_multiple_oxidized_tags_is_not_exported(self):
        self.role.tags.add(self.tag, Tag.objects.create(name="oxidized-core", slug="oxidized-core"))
        self.device.device_type.tags.add(self.model_tag)
        self.assertEqual(render_oxidized_nodes(), [])

    def test_invalid_oxidized_tag_is_rejected(self):
        self.role.tags.add(Tag.objects.create(name="oxidized-not valid", slug="oxidized-not-valid"))
        self.device.device_type.tags.add(self.model_tag)
        with self.assertRaises(ExportValidationError):
            render_oxidized_device(self.device)

    def test_tag_name_not_slug_is_parsed(self):
        tag = Tag.objects.create(name="oxidized-gp.on", slug="a-completely-different-slug")
        self.role.tags.add(tag)
        self.device.device_type.tags.add(self.model_tag)
        self.assertEqual(render_oxidized_device(self.device)["group"], "gp.on")

    def test_device_type_without_model_tag_is_not_exported(self):
        self.role.tags.add(self.tag)
        with self.assertRaises(ExportValidationError):
            render_oxidized_device(self.device)

    def test_http_source_requires_device_view_permission(self):
        user = get_user_model().objects.create_user(username="oxidized-source")
        self.client.force_login(user)

        response = self.client.get(reverse("plugins-api:netbox_oxidized_sync-api:oxidized_nodes"))

        self.assertEqual(response.status_code, 403)

    def test_http_source_returns_json_for_authorized_user(self):
        self.role.tags.add(self.tag)
        self.device.device_type.tags.add(self.model_tag)
        user = get_user_model().objects.create_superuser(
            username="oxidized-source-authorized",
            email="oxidized-source@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("plugins-api:netbox_oxidized_sync-api:oxidized_nodes"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [{"name": "OLT-NETBOX", "ip": "192.0.2.50", "model": "zteolt", "group": "gpon"}],
        )

    def test_device_tag_does_not_select_group(self):
        self.device.tags.add(self.tag)
        with self.assertRaises(ExportValidationError):
            render_oxidized_device(self.device)

    def test_device_type_model_tag_takes_precedence_over_mapping(self):
        self.role.tags.add(self.tag)
        self.device.device_type.tags.add(
            Tag.objects.create(name="oxidizedmodel-bdcomolt", slug="oxidizedmodel-bdcomolt")
        )

        self.assertEqual(render_oxidized_device(self.device)["model"], "bdcomolt")

    def test_invalid_device_type_model_tag_is_rejected_without_fallback(self):
        self.role.tags.add(self.tag)
        self.device.device_type.tags.add(
            Tag.objects.create(name="oxidizedmodel-not valid", slug="oxidizedmodel-not-valid")
        )

        with self.assertRaises(ExportValidationError):
            render_oxidized_device(self.device)

    def test_plugin_model_api_serializes_aliases(self):
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.OXIDIZED,
            value="olt-api-alias",
        )
        user = get_user_model().objects.create_superuser(
            username="oxidized-api",
            email="oxidized-api@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        response = self.client.get("/api/plugins/oxidized-sync/aliases/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 1)
        self.assertEqual(response.json()["results"][0]["value"], "olt-api-alias")

    def test_alias_resolver_searches_every_source(self):
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.ZABBIX_HOST,
            value="GPON-MSK-01",
        )
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.MANUAL,
            value="gpon-mSk-01",
        )
        user = get_user_model().objects.create_superuser(
            username="alias-resolver",
            email="alias-resolver@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        response = self.client.get(
            reverse("plugins-api:netbox_oxidized_sync-api:resolve_device"),
            {"name": "  GPON-MSK-01  "},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["device"]["id"], self.device.pk)
        self.assertEqual(response.json()["normalized_name"], "gpon-msk-01")
        self.assertEqual({item["source"] for item in response.json()["aliases"]}, {"zabbix_host", "manual"})

    def test_alias_resolver_returns_conflict_for_multiple_devices(self):
        second_device = Device.objects.create(
            name="OLT-NETBOX-SECOND",
            site=self.device.site,
            role=self.role,
            device_type=self.device.device_type,
        )
        DeviceAlias.objects.create(
            device=self.device,
            source=DeviceAlias.Source.ZABBIX_HOST,
            value="shared-name",
        )
        DeviceAlias.objects.create(
            device=second_device,
            source=DeviceAlias.Source.MANUAL,
            value="shared-name",
        )
        user = get_user_model().objects.create_superuser(
            username="alias-resolver-conflict",
            email="alias-resolver-conflict@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        response = self.client.get(
            reverse("plugins-api:netbox_oxidized_sync-api:resolve_device"),
            {"name": "shared-name"},
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["device_ids"], sorted([self.device.pk, second_device.pk]))

    def test_alias_resolver_requires_name(self):
        user = get_user_model().objects.create_superuser(
            username="alias-resolver-empty",
            email="alias-resolver-empty@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        response = self.client.get(reverse("plugins-api:netbox_oxidized_sync-api:resolve_device"))

        self.assertEqual(response.status_code, 400)
