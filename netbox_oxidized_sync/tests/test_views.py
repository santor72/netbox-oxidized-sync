from unittest.mock import patch

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from netbox_oxidized_sync.choices import CandidateStatusChoices, SyncDirectionChoices
from netbox_oxidized_sync.models import DiscoveryCandidate, OxidizedBinding, SyncRun


class DiscoverViewTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser(
            username="discover-view-user",
            email="discover-view-user@example.test",
            password="not-used-by-test",
        )

    @patch("netbox_oxidized_sync.views.DiscoverOxidizedNodesJob.enqueue_once")
    def test_discovery_uses_deduplicating_enqueue(self, enqueue_once):
        self.client.force_login(self.user)

        response = self.client.post(reverse("plugins:netbox_oxidized_sync:discover"))

        self.assertRedirects(response, reverse("plugins:netbox_oxidized_sync:discoverycandidate_list"))
        enqueue_once.assert_called_once_with()

    def test_candidate_and_sync_run_lists_do_not_require_unregistered_edit_views(self):
        DiscoveryCandidate.objects.create(node_name="unmatched-olt", group="gpon")
        SyncRun.objects.create(direction=SyncDirectionChoices.DISCOVERY)
        self.client.force_login(self.user)

        candidates = self.client.get(reverse("plugins:netbox_oxidized_sync:discoverycandidate_list"))
        sync_runs = self.client.get(reverse("plugins:netbox_oxidized_sync:syncrun_list"))

        self.assertEqual(candidates.status_code, 200)
        self.assertEqual(sync_runs.status_code, 200)

    def test_candidate_list_defaults_to_pending_review(self):
        DiscoveryCandidate.objects.create(node_name="pending-olt")
        DiscoveryCandidate.objects.create(node_name="accepted-olt", status=CandidateStatusChoices.ACCEPTED)
        DiscoveryCandidate.objects.create(node_name="rejected-olt", status=CandidateStatusChoices.REJECTED)
        self.client.force_login(self.user)
        url = reverse("plugins:netbox_oxidized_sync:discoverycandidate_list")

        response = self.client.get(url)
        self.assertContains(response, "pending-olt")
        self.assertNotContains(response, "accepted-olt")
        self.assertNotContains(response, "rejected-olt")

        history = self.client.get(url, {"status": [CandidateStatusChoices.ACCEPTED, CandidateStatusChoices.REJECTED]})
        self.assertContains(history, "accepted-olt")
        self.assertContains(history, "rejected-olt")
        self.assertNotContains(history, "pending-olt")

    def test_binding_detail_view_renders(self):
        manufacturer = Manufacturer.objects.create(name="Binding test manufacturer", slug="binding-test-manufacturer")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="Binding test device",
            slug="binding-test-device",
        )
        site = Site.objects.create(name="Binding test site", slug="binding-test-site")
        role = DeviceRole.objects.create(name="Binding test role", slug="binding-test-role")
        device = Device.objects.create(
            name="binding-test-device",
            site=site,
            role=role,
            device_type=device_type,
        )
        binding = OxidizedBinding.objects.create(device=device, node_name="binding-test-node")
        self.client.force_login(self.user)

        response = self.client.get(reverse("plugins:netbox_oxidized_sync:oxidizedbinding", args=[binding.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "binding-test-node")
