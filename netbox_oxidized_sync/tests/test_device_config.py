from unittest.mock import Mock, patch

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from netbox_oxidized_sync.models import OxidizedBinding
from netbox_oxidized_sync.services import OxidizedClient
from netbox_oxidized_sync.views import DeviceOxidizedConfigView


class DeviceOxidizedConfigTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        manufacturer = Manufacturer.objects.create(name="ZTE", slug="zte-config-tab")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="C320",
            slug="zte-c320-config-tab",
        )
        site = Site.objects.create(name="Config tab site", slug="config-tab-site")
        role = DeviceRole.objects.create(name="OLT", slug="olt-config-tab")
        cls.device = Device.objects.create(
            name="OLT-CONFIG-01",
            site=site,
            role=role,
            device_type=device_type,
        )

    def test_config_tab_is_hidden_without_oxidized_binding(self):
        self.assertIsNone(DeviceOxidizedConfigView.tab.render(self.device))

    def test_config_tab_fetches_live_configuration_for_bound_device(self):
        OxidizedBinding.objects.create(device=self.device, node_name="olt-external", group="gpon")
        user = get_user_model().objects.create_superuser(
            username="config-tab-user",
            email="config-tab-user@example.test",
            password="not-used-by-test",
        )
        self.client.force_login(user)

        with patch(
            "netbox_oxidized_sync.views.OxidizedClient.fetch_configuration",
            return_value="hostname OLT-CONFIG-01\n",
        ) as fetch_configuration:
            response = self.client.get(reverse("dcim:device_oxidized_config", args=[self.device.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "hostname OLT-CONFIG-01")
        fetch_configuration.assert_called_once_with(node_name="olt-external", group="gpon")

    @patch("netbox_oxidized_sync.services.requests.get")
    def test_client_fetches_group_scoped_configuration_without_storing_it(self, get):
        response = Mock()
        response.text = "! live configuration\n"
        get.return_value = response

        configuration = OxidizedClient(url="https://oxidized.example", token="token").fetch_configuration(
            node_name="olt core/01",
            group="gpon core",
        )

        self.assertEqual(configuration, "! live configuration\n")
        get.assert_called_once_with(
            "https://oxidized.example/node/fetch/gpon%20core/olt%20core%2F01",
            headers={"Authorization": "Token token", "Accept": "text/plain"},
            timeout=30,
            verify=True,
        )
