from dcim.models import Device
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import ValidationError
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from netbox.views import generic
from utilities.views import ViewTab, register_model_view

from . import filtersets, forms, tables
from .ip_sync import (
    apply_address_conflict,
    close_address_conflict,
    delete_vanished_address,
    reassign_address_conflict,
    unassign_vanished_address,
    update_address_mask,
)
from .jobs import DiscoverOxidizedNodesJob, SyncInterfaceAddressesJob
from .models import (
    AddressConflict,
    AddressObservation,
    AliasConflict,
    DeviceAlias,
    DiscoveryCandidate,
    OxidizedBinding,
    SyncRun,
)
from .pppoe_sync import close_alias_conflict, transfer_alias
from .services import IntegrationError, OxidizedClient, merge_candidate, onboard_candidate, reject_candidate


@register_model_view(Device, "oxidized_config", path="config")
class DeviceOxidizedConfigView(generic.ObjectView):
    """Render a live Oxidized configuration for a bound Device."""

    queryset = Device.objects.all()
    template_name = "netbox_oxidized_sync/device_config.html"
    additional_permissions = ("netbox_oxidized_sync.view_oxidizedbinding",)
    tab = ViewTab(
        label="Config",
        visible=lambda device: OxidizedBinding.objects.filter(device=device).exists(),
        permission="netbox_oxidized_sync.view_oxidizedbinding",
        weight=900,
    )

    def get_extra_context(self, request, instance):
        binding = OxidizedBinding.objects.filter(device=instance).first()
        context = {"binding": binding, "configuration": "", "configuration_error": ""}
        if binding is None:
            return context
        try:
            context["configuration"] = OxidizedClient().fetch_configuration(
                node_name=binding.node_name,
                group=binding.group,
            )
        except IntegrationError as exc:
            context["configuration_error"] = str(exc)
        return context


@register_model_view(DeviceAlias, name="list")
class DeviceAliasListView(generic.ObjectListView):
    queryset = DeviceAlias.objects.select_related("device")
    table = tables.DeviceAliasTable
    filterset = filtersets.DeviceAliasFilterSet


@register_model_view(DeviceAlias)
class DeviceAliasView(generic.ObjectView):
    queryset = DeviceAlias.objects.select_related("device")


@register_model_view(DeviceAlias, "edit")
class DeviceAliasEditView(generic.ObjectEditView):
    queryset = DeviceAlias.objects.all()
    form = forms.DeviceAliasForm


@register_model_view(DeviceAlias, "delete")
class DeviceAliasDeleteView(generic.ObjectDeleteView):
    queryset = DeviceAlias.objects.all()


@register_model_view(OxidizedBinding, name="list")
class OxidizedBindingListView(generic.ObjectListView):
    queryset = OxidizedBinding.objects.select_related("device")
    table = tables.OxidizedBindingTable
    filterset = filtersets.OxidizedBindingFilterSet


@register_model_view(OxidizedBinding)
class OxidizedBindingView(generic.ObjectView):
    queryset = OxidizedBinding.objects.select_related("device")


@register_model_view(OxidizedBinding, "edit")
class OxidizedBindingEditView(generic.ObjectEditView):
    queryset = OxidizedBinding.objects.all()
    form = forms.OxidizedBindingForm


@register_model_view(OxidizedBinding, "delete")
class OxidizedBindingDeleteView(generic.ObjectDeleteView):
    queryset = OxidizedBinding.objects.all()


@register_model_view(DiscoveryCandidate, name="list")
class DiscoveryCandidateListView(generic.ObjectListView):
    queryset = DiscoveryCandidate.objects.select_related("manufacturer", "device_type", "platform")
    table = tables.DiscoveryCandidateTable
    filterset = filtersets.DiscoveryCandidateQueueFilterSet
    filterset_form = forms.DiscoveryCandidateFilterForm


@register_model_view(DiscoveryCandidate)
class DiscoveryCandidateView(generic.ObjectView):
    queryset = DiscoveryCandidate.objects.select_related("manufacturer", "device_type", "platform")
    template_name = "netbox_oxidized_sync/candidate.html"


@register_model_view(SyncRun, name="list")
class SyncRunListView(generic.ObjectListView):
    queryset = SyncRun.objects.all()
    table = tables.SyncRunTable
    filterset = filtersets.SyncRunFilterSet


@register_model_view(SyncRun)
class SyncRunView(generic.ObjectView):
    queryset = SyncRun.objects.all()


@register_model_view(AddressObservation, name="list")
class AddressObservationListView(generic.ObjectListView):
    queryset = AddressObservation.objects.select_related("device", "ip_address", "interface")
    table = tables.AddressObservationTable
    filterset = filtersets.AddressObservationFilterSet
    actions = ()


@register_model_view(AddressObservation)
class AddressObservationView(generic.ObjectView):
    queryset = AddressObservation.objects.select_related("device", "ip_address", "interface")
    template_name = "netbox_oxidized_sync/addressobservation.html"
    actions = ()


class AddressSyncView(PermissionRequiredMixin, View):
    permission_required = "netbox_oxidized_sync.add_syncrun"

    def get(self, request):
        return render(request, "netbox_oxidized_sync/address_sync.html")

    def post(self, request):
        SyncInterfaceAddressesJob.enqueue_once()
        messages.success(request, "Interface address sync Job has been queued or is already running.")
        return redirect("plugins:netbox_oxidized_sync:addressobservation_list")


class DiscoverView(PermissionRequiredMixin, View):
    permission_required = "netbox_oxidized_sync.add_syncrun"

    def get(self, request):
        return render(request, "netbox_oxidized_sync/discover.html")

    def post(self, request):
        DiscoverOxidizedNodesJob.enqueue_once()
        messages.success(request, "Oxidized discovery Job has been queued or is already running.")
        return redirect("plugins:netbox_oxidized_sync:discoverycandidate_list")


class CandidateOnboardView(PermissionRequiredMixin, View):
    permission_required = "dcim.add_device"
    template_name = "netbox_oxidized_sync/candidate_onboard.html"
    queryset = DiscoveryCandidate.objects.select_related("device_type", "platform")

    def get(self, request, pk):
        candidate = get_object_or_404(self.queryset, pk=pk)
        return render(
            request,
            self.template_name,
            {
                "object": candidate,
                "form": forms.CandidateOnboardingForm(candidate=candidate),
                "return_url": candidate.get_absolute_url(),
            },
        )

    def post(self, request, pk):
        candidate = get_object_or_404(self.queryset, pk=pk)
        form = forms.CandidateOnboardingForm(request.POST, candidate=candidate)
        if not form.is_valid():
            return render(
                request,
                self.template_name,
                {
                    "object": candidate,
                    "form": form,
                    "return_url": candidate.get_absolute_url(),
                },
            )
        device = onboard_candidate(candidate=candidate, **form.cleaned_data)
        messages.success(request, f"Device {device} created and bound to Oxidized.")
        return redirect(device.get_absolute_url())


class CandidateMergeView(PermissionRequiredMixin, View):
    """Bind a reviewed candidate to an already existing DCIM Device."""

    permission_required = "dcim.change_device"

    def get(self, request, pk):
        candidate = get_object_or_404(DiscoveryCandidate.objects.all(), pk=pk)
        return render(
            request,
            "netbox_oxidized_sync/candidate_merge.html",
            {
                "object": candidate,
                "form": forms.CandidateMergeForm(),
                "return_url": candidate.get_absolute_url(),
            },
        )

    def post(self, request, pk):
        candidate = get_object_or_404(DiscoveryCandidate.objects.all(), pk=pk)
        form = forms.CandidateMergeForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Select an existing Device to merge the candidate.")
            return redirect(candidate.get_absolute_url())
        device = merge_candidate(candidate=candidate, device=form.cleaned_data["device"])
        messages.success(request, f"Candidate merged with {device}.")
        return redirect(device.get_absolute_url())


class CandidateRejectView(PermissionRequiredMixin, View):
    permission_required = "netbox_oxidized_sync.change_discoverycandidate"

    def post(self, request, pk):
        candidate = get_object_or_404(DiscoveryCandidate.objects.all(), pk=pk)
        reject_candidate(candidate)
        messages.success(request, "Candidate rejected.")
        return redirect(candidate.get_absolute_url())


class CandidateRefreshView(PermissionRequiredMixin, View):
    """Refresh all Oxidized observations; the selected candidate is retained."""

    permission_required = "netbox_oxidized_sync.add_syncrun"

    def post(self, request, pk):
        candidate = get_object_or_404(DiscoveryCandidate.objects.all(), pk=pk)
        DiscoverOxidizedNodesJob.enqueue_once()
        messages.success(request, f"Discovery refresh for {candidate.node_name} has been queued or is already running.")
        return redirect(candidate.get_absolute_url())


class AliasConflictView(PermissionRequiredMixin, View):
    permission_required = (
        "netbox_oxidized_sync.view_aliasconflict",
        "netbox_oxidized_sync.view_devicealias",
        "dcim.view_device",
    )

    def get_queryset(self, request):
        devices = Device.objects.restrict(request.user, "view")
        aliases = DeviceAlias.objects.restrict(request.user, "view")
        return AliasConflict.objects.restrict(request.user, "view").filter(
            alias__in=aliases,
            owner__in=devices,
            owner_id=F("alias__device_id"),
            observed_device__in=devices,
            resolved_at__isnull=True,
        )

    def get(self, request, pk=None, *, close=False):
        conflicts = self.get_queryset(request).select_related("alias", "owner", "observed_device")
        editable_aliases = DeviceAlias.objects.restrict(request.user, "change")
        editable_conflicts = AliasConflict.objects.restrict(request.user, "change")
        closable = conflicts.filter(pk__in=editable_conflicts)
        return render(request, "netbox_oxidized_sync/aliasconflicts.html", {
            "conflicts": list(conflicts),
            "closable": set(closable.values_list("pk", flat=True)),
            "transferable": set(closable.filter(alias__in=editable_aliases).values_list("pk", flat=True)),
        })

    def post(self, request, pk=None, *, close=False):
        editable_conflicts = AliasConflict.objects.restrict(request.user, "change")
        conflicts = self.get_queryset(request).filter(pk__in=editable_conflicts)
        if not close:
            conflicts = conflicts.filter(alias__in=DeviceAlias.objects.restrict(request.user, "change"))
        conflict = get_object_or_404(conflicts, pk=pk)
        try:
            if close:
                close_alias_conflict(conflict, request.user)
                messages.success(request, "PPPoE alias conflict closed.")
            else:
                transfer_alias(conflict, request.user)
                messages.success(request, "PPPoE alias transferred.")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        return redirect("plugins:netbox_oxidized_sync:aliasconflict_list")


class AddressConflictView(PermissionRequiredMixin, View):
    permission_required = (
        "netbox_oxidized_sync.view_addressconflict",
        "netbox_oxidized_sync.view_addressobservation",
        "dcim.view_device",
    )
    actions = {
        "apply": apply_address_conflict,
        "reassign": reassign_address_conflict,
        "mask": update_address_mask,
        "unassign": unassign_vanished_address,
        "delete": delete_vanished_address,
        "close": close_address_conflict,
    }

    def get_queryset(self, request):
        devices = Device.objects.restrict(request.user, "view")
        observations = AddressObservation.objects.restrict(request.user, "view")
        return AddressConflict.objects.restrict(request.user, "view").filter(
            observation__in=observations,
            observed_device__in=devices,
            resolved_at__isnull=True,
        )

    def get(self, request, pk=None, action=None):
        conflicts = self.get_queryset(request).select_related(
            "observation", "observation__device", "ip_address", "owner", "observed_device"
        )
        editable = set(
            self.get_queryset(request)
            .filter(pk__in=AddressConflict.objects.restrict(request.user, "change"))
            .values_list("pk", flat=True)
        )
        return render(
            request,
            "netbox_oxidized_sync/addressconflicts.html",
            {"conflicts": list(conflicts), "editable": editable},
        )

    def post(self, request, pk=None, action=None):
        conflicts = self.get_queryset(request).filter(pk__in=AddressConflict.objects.restrict(request.user, "change"))
        conflict = get_object_or_404(conflicts, pk=pk)
        handler = self.actions.get(action)
        if handler is None:
            messages.error(request, "Unknown address conflict action.")
            return redirect("plugins:netbox_oxidized_sync:addressconflict_list")
        try:
            handler(conflict, request.user)
            messages.success(request, "Address conflict updated.")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        return redirect("plugins:netbox_oxidized_sync:addressconflict_list")
