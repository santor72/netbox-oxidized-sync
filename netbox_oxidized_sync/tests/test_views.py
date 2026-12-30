from unittest.mock import patch

from dcim.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from netbox_oxidized_sync.choices import (
    AddressConflictKindChoices,
    AddressObservationStatusChoices,
    CandidateStatusChoices,
    SyncDirectionChoices,
)
from netbox_oxidized_sync.models import (
    AddressConflict,
    AddressObservation,
    DiscoveryCandidate,
    OxidizedBinding,
    SyncRun,
)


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

    def test_interface_address_pages_render_without_edit_views(self):
        manufacturer = Manufacturer.objects.create(name="Address view manufacturer", slug="address-view-manufacturer")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="Address view device",
            slug="address-view-device",
        )
        site = Site.objects.create(name="Address view site", slug="address-view-site")
        role = DeviceRole.objects.create(name="Address view role", slug="address-view-role")
        device = Device.objects.create(
            name="address-view-device",
            site=site,
            role=role,
            device_type=device_type,
        )
        observation = AddressObservation.objects.create(
            device=device,
            interface_name="vlan20",
            address="192.0.2.20/24",
            host="192.0.2.20",
            status=AddressObservationStatusChoices.CONFLICT,
        )
        self.client.force_login(self.user)

        listing = self.client.get(reverse("plugins:netbox_oxidized_sync:addressobservation_list"))
        detail = self.client.get(observation.get_absolute_url())

        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "192.0.2.20/24")
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "vlan20")

    def test_address_conflict_apply_locks_nullable_ip(self):
        manufacturer = Manufacturer.objects.create(name="Conflict view manufacturer", slug="conflict-view-manufacturer")
        device_type = DeviceType.objects.create(
            manufacturer=manufacturer,
            model="Conflict view device",
            slug="conflict-view-device",
        )
        site = Site.objects.create(name="Conflict view site", slug="conflict-view-site")
        role = DeviceRole.objects.create(name="Conflict view role", slug="conflict-view-role")
        device = Device.objects.create(
            name="conflict-view-device",
            site=site,
            role=role,
            device_type=device_type,
        )
        observation = AddressObservation.objects.create(
            device=device,
            interface_name="GigabitEthernet0/0/1",
            address="192.0.2.30/24",
            host="192.0.2.30",
            logical=False,
            status=AddressObservationStatusChoices.CONFLICT,
        )
        now = timezone.now()
        conflict = AddressConflict.objects.create(
            kind=AddressConflictKindChoices.MISSING_INTERFACE,
            observation=observation,
            observed_device=device,
            detail="Physical interface is missing.",
            first_seen=now,
            last_seen=now,
        )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("plugins:netbox_oxidized_sync:addressconflict_action", args=[conflict.pk, "apply"])
        )

        self.assertRedirects(response, reverse("plugins:netbox_oxidized_sync:addressconflict_list"))
        conflict.refresh_from_db()
        self.assertIsNone(conflict.resolved_at)
