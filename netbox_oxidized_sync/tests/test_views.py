from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from netbox_oxidized_sync.choices import SyncDirectionChoices
from netbox_oxidized_sync.models import DiscoveryCandidate, SyncRun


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
