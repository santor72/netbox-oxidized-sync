from netbox.plugins.templates import PluginTemplateExtension


class DiscoveryCandidateListButtons(PluginTemplateExtension):
    """Expose discovery where operators review its results."""

    models = ["netbox_oxidized_sync.discoverycandidate"]

    def list_buttons(self):
        if not self.context["request"].user.has_perm("netbox_oxidized_sync.add_syncrun"):
            return ""
        return self.render("netbox_oxidized_sync/inc/discover_button.html")


template_extensions = [DiscoveryCandidateListButtons]
