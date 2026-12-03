from dcim.choices import DeviceStatusChoices
from dcim.models import Device, DeviceRole, DeviceType, Site
from django import forms
from extras.models import Tag
from netbox.forms import NetBoxModelFilterSetForm, NetBoxModelForm
from utilities.forms.fields import DynamicModelChoiceField, DynamicModelMultipleChoiceField
from utilities.forms.rendering import FieldSet

from .choices import CandidateStatusChoices
from .models import DeviceAlias, DiscoveryCandidate, OxidizedBinding


class DeviceAliasForm(NetBoxModelForm):
    class Meta:
        model = DeviceAlias
        fields = ("device", "source", "value", "external_group", "is_primary", "managed_by")


class OxidizedBindingForm(NetBoxModelForm):
    class Meta:
        model = OxidizedBinding
        fields = ("device", "node_name", "group", "model", "node_ip", "marker")


class DiscoveryCandidateFilterForm(NetBoxModelFilterSetForm):
    model = DiscoveryCandidate
    status = forms.MultipleChoiceField(choices=CandidateStatusChoices, required=False)


class CandidateOnboardingForm(forms.Form):
    site = DynamicModelChoiceField(queryset=Site.objects.all())
    role = DynamicModelChoiceField(queryset=DeviceRole.objects.all())
    name = forms.CharField(max_length=64)
    device_type = DynamicModelChoiceField(queryset=DeviceType.objects.all())
    address = forms.CharField(required=False, help_text="Management address, with optional CIDR prefix.")
    management_interface = forms.CharField(max_length=100, required=False, initial="mgmt0")
    status = forms.ChoiceField(choices=DeviceStatusChoices, initial=DeviceStatusChoices.STATUS_ACTIVE)
    tags = DynamicModelMultipleChoiceField(queryset=Tag.objects.all(), required=False)
    fieldsets = (
        FieldSet(
            "site",
            "role",
            "name",
            "device_type",
            "address",
            "management_interface",
            "status",
            "tags",
            name="New Device",
        ),
    )

    def __init__(self, *args, candidate: DiscoveryCandidate, **kwargs):
        super().__init__(*args, **kwargs)
        self.candidate = candidate
        self.fields["name"].initial = candidate.sys_name or candidate.node_name
        self.fields["device_type"].initial = candidate.device_type
        self.fields["address"].initial = candidate.node_ip or ""


class CandidateMergeForm(forms.Form):
    device = DynamicModelChoiceField(queryset=Device.objects.all())
