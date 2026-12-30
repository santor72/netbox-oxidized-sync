from netbox.plugins import PluginMenu, PluginMenuButton, PluginMenuItem

menu = PluginMenu(
    label="Oxidized Sync",
    groups=(
        (
            "Synchronization",
            (
                PluginMenuItem(
                    link="plugins:netbox_oxidized_sync:discoverycandidate_list",
                    link_text="Candidates",
                    buttons=(
                        PluginMenuButton(
                            link="plugins:netbox_oxidized_sync:discover", title="Discover", icon_class="mdi mdi-sync"
                        ),
                    ),
                ),
                PluginMenuItem(link="plugins:netbox_oxidized_sync:oxidizedbinding_list", link_text="Bindings"),
                PluginMenuItem(link="plugins:netbox_oxidized_sync:devicealias_list", link_text="Aliases"),
                PluginMenuItem(
                    link="plugins:netbox_oxidized_sync:addressobservation_list",
                    link_text="Interface addresses",
                    buttons=(
                        PluginMenuButton(
                            link="plugins:netbox_oxidized_sync:addressobservation_sync",
                            title="Sync addresses",
                            icon_class="mdi mdi-ip-network",
                        ),
                    ),
                ),
                PluginMenuItem(
                    link="plugins:netbox_oxidized_sync:addressconflict_list",
                    link_text="Address conflicts",
                    permissions=(
                        "netbox_oxidized_sync.view_addressconflict",
                        "netbox_oxidized_sync.view_addressobservation",
                        "dcim.view_device",
                    ),
                ),
                PluginMenuItem(
                    link="plugins:netbox_oxidized_sync:aliasconflict_list",
                    link_text="Alias conflicts",
                    permissions=(
                        "netbox_oxidized_sync.view_aliasconflict",
                        "netbox_oxidized_sync.view_devicealias",
                        "dcim.view_device",
                    ),
                ),
                PluginMenuItem(link="plugins:netbox_oxidized_sync:syncrun_list", link_text="Sync runs"),
            ),
        ),
    ),
)
