from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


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
