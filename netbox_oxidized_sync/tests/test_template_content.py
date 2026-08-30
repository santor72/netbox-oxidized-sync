from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase
from django.urls import reverse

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
