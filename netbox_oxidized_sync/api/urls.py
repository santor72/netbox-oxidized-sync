from django.urls import path
from netbox.api.routers import NetBoxRouter

from . import views

router = NetBoxRouter()
router.register("aliases", views.DeviceAliasViewSet)
router.register("bindings", views.OxidizedBindingViewSet)
router.register("candidates", views.DiscoveryCandidateViewSet)
router.register("sync-runs", views.SyncRunViewSet)

urlpatterns = router.urls + [
    path("oxidized/nodes/", views.OxidizedHTTPSourceView.as_view(), name="oxidized_nodes"),
    path("resolve-device/", views.ResolveDeviceByAliasView.as_view(), name="resolve_device"),
]
