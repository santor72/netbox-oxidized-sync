from netbox.plugins.templates import PluginTemplateExtension

from .models import DeviceAlias


class DiscoveryCandidateListButtons(PluginTemplateExtension):
    """Expose discovery where operators review its results."""

    models = ["netbox_oxidized_sync.discoverycandidate"]

    def list_buttons(self):
        if not self.context["request"].user.has_perm("netbox_oxidized_sync.add_syncrun"):
            return ""
        return self.render("netbox_oxidized_sync/inc/discover_button.html")


class DeviceAliasesPanel(PluginTemplateExtension):
    models = ["dcim.device"]

    def right_page(self):
        device = self.context["object"]
        user = self.context["request"].user
        aliases = list(
            DeviceAlias.objects.restrict(user, "view")
            .filter(device=device)
            .order_by("-is_primary", "source", "value", "pk")[:5]
        )
        if not aliases:
            return ""
        return self.render(
            "netbox_oxidized_sync/inc/device_aliases.html",
            extra_context={"aliases": aliases},
        )


template_extensions = [DiscoveryCandidateListButtons, DeviceAliasesPanel]
