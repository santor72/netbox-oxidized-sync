from core.models import ObjectType
from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse
from users.models import ObjectPermission

from netbox_oxidized_sync.models import DeviceAlias
from netbox_oxidized_sync.template_content import DiscoveryCandidateListButtons


class DiscoveryCandidateListButtonsTestCase(TestCase):
    def test_discover_button_is_rendered_for_authorized_user(self):
        request = RequestFactory().get("/")
        request.user = get_user_model().objects.create_superuser(
            username="discover-button-user",
            email="discover-button-user@example.test",
            password="not-used-by-test",
        )

        content = DiscoveryCandidateListButtons({"request": request}).list_buttons()

        self.assertIn(reverse("plugins:netbox_oxidized_sync:discover"), content)
        self.assertIn("Discover", content)

    def test_discover_button_is_hidden_for_unauthorized_user(self):
        request = RequestFactory().get("/")
        request.user = get_user_model().objects.create_user(
            username="no-discover-button-user",
            password="not-used-by-test",
        )

        content = DiscoveryCandidateListButtons({"request": request}).list_buttons()

        self.assertEqual(content, "")


class DeviceAliasesPanelTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte")
        device_type = DeviceType.objects.create(manufacturer=manufacturer, model="C320", slug="c320")
        site = Site.objects.create(name="Test site", slug="test-site")
        role = DeviceRole.objects.create(name="OLT", slug="olt")
        cls.device = Device.objects.create(name="OLT-01", site=site, role=role, device_type=device_type)
        cls.other_device = Device.objects.create(name="OLT-02", site=site, role=role, device_type=device_type)
        cls.primary_alias = DeviceAlias.objects.create(
            device=cls.device, source=DeviceAlias.Source.ZABBIX_HOST, value="zabbix-olt-01", is_primary=True
        )
        cls.pppoe_aliases = [
            DeviceAlias.objects.create(
                device=cls.device, source=DeviceAlias.Source.PPPOE_CIRCUIT_ID, value=f"circuit-{index}"
            )
            for index in range(5)
        ]
        cls.device_url = reverse("dcim:device", args=[cls.device.pk])

    def test_device_overview_link_and_preview(self):
        user = get_user_model().objects.create_superuser(username="alias-admin")
        self.client.force_login(user)

        response = self.client.get(self.device_url)

        self.assertContains(response, f'href="{self.primary_alias.get_absolute_url()}">{self.primary_alias.value}</a>')
        self.assertContains(response, "Zabbix host")
        self.assertContains(response, "PPPoE Circuit ID")
        self.assertContains(response, ">Primary</span>")
        self.assertContains(response, self.pppoe_aliases[3].value)
        self.assertNotContains(response, self.pppoe_aliases[4].value)
        list_url = reverse("plugins:netbox_oxidized_sync:devicealias_list")
        self.assertContains(response, f'href="{list_url}?device_id={self.device.pk}"')

        response = self.client.get(reverse("dcim:device", args=[self.other_device.pk]))
        self.assertNotContains(response, "View all aliases")

    def test_device_overview_respects_alias_permissions(self):
        user = get_user_model().objects.create_user(username="alias-viewer")
        device_permission = ObjectPermission.objects.create(name="View devices", actions=["view"])
        device_permission.object_types.add(ObjectType.objects.get_for_model(Device))
        device_permission.users.add(user)
        self.client.force_login(user)

        response = self.client.get(self.device_url)
        self.assertNotContains(response, "View all aliases")
        self.assertNotContains(response, self.primary_alias.value)

        alias_permission = ObjectPermission.objects.create(
            name="View one alias", actions=["view"], constraints={"pk": self.pppoe_aliases[4].pk}
        )
        alias_permission.object_types.add(ObjectType.objects.get_for_model(DeviceAlias))
        alias_permission.users.add(user)

        response = self.client.get(self.device_url)
        self.assertContains(response, self.pppoe_aliases[4].value)
        self.assertNotContains(response, self.primary_alias.value)
