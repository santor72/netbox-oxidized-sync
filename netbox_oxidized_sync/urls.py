from django.urls import path
from netbox.views.generic import ObjectChangeLogView

from . import models, views

urlpatterns = [
    path("address-conflicts/", views.AddressConflictView.as_view(), name="addressconflict_list"),
    path(
        "address-conflicts/<int:pk>/<str:action>/",
        views.AddressConflictView.as_view(),
        name="addressconflict_action",
    ),
    path("addresses/", views.AddressObservationListView.as_view(), name="addressobservation_list"),
    path("addresses/sync/", views.AddressSyncView.as_view(), name="addressobservation_sync"),
    path("addresses/<int:pk>/", views.AddressObservationView.as_view(), name="addressobservation"),
    path(
        "addresses/<int:pk>/changelog/",
        ObjectChangeLogView.as_view(),
        name="addressobservation_changelog",
        kwargs={"model": models.AddressObservation},
    ),
    path("alias-conflicts/", views.AliasConflictView.as_view(), name="aliasconflict_list"),
    path("alias-conflicts/<int:pk>/transfer/", views.AliasConflictView.as_view(), name="aliasconflict_transfer"),
    path("alias-conflicts/<int:pk>/close/", views.AliasConflictView.as_view(), {"close": True}, "aliasconflict_close"),
    path("aliases/", views.DeviceAliasListView.as_view(), name="devicealias_list"),
    path("aliases/add/", views.DeviceAliasEditView.as_view(), name="devicealias_add"),
    path("aliases/<int:pk>/", views.DeviceAliasView.as_view(), name="devicealias"),
    path("aliases/<int:pk>/edit/", views.DeviceAliasEditView.as_view(), name="devicealias_edit"),
    path("aliases/<int:pk>/delete/", views.DeviceAliasDeleteView.as_view(), name="devicealias_delete"),
    path(
        "aliases/<int:pk>/changelog/",
        ObjectChangeLogView.as_view(),
        name="devicealias_changelog",
        kwargs={"model": models.DeviceAlias},
    ),
    path("bindings/", views.OxidizedBindingListView.as_view(), name="oxidizedbinding_list"),
    path("bindings/add/", views.OxidizedBindingEditView.as_view(), name="oxidizedbinding_add"),
    path("bindings/<int:pk>/", views.OxidizedBindingView.as_view(), name="oxidizedbinding"),
    path("bindings/<int:pk>/edit/", views.OxidizedBindingEditView.as_view(), name="oxidizedbinding_edit"),
    path("bindings/<int:pk>/delete/", views.OxidizedBindingDeleteView.as_view(), name="oxidizedbinding_delete"),
    path(
        "bindings/<int:pk>/changelog/",
        ObjectChangeLogView.as_view(),
        name="oxidizedbinding_changelog",
        kwargs={"model": models.OxidizedBinding},
    ),
    path("candidates/", views.DiscoveryCandidateListView.as_view(), name="discoverycandidate_list"),
    path("candidates/discover/", views.DiscoverView.as_view(), name="discover"),
    path("candidates/<int:pk>/", views.DiscoveryCandidateView.as_view(), name="discoverycandidate"),
    path("candidates/<int:pk>/onboard/", views.CandidateOnboardView.as_view(), name="discoverycandidate_onboard"),
    path("candidates/<int:pk>/merge/", views.CandidateMergeView.as_view(), name="discoverycandidate_merge"),
    path("candidates/<int:pk>/reject/", views.CandidateRejectView.as_view(), name="discoverycandidate_reject"),
    path("candidates/<int:pk>/refresh/", views.CandidateRefreshView.as_view(), name="discoverycandidate_refresh"),
    path(
        "candidates/<int:pk>/changelog/",
        ObjectChangeLogView.as_view(),
        name="discoverycandidate_changelog",
        kwargs={"model": models.DiscoveryCandidate},
    ),
    path("sync-runs/", views.SyncRunListView.as_view(), name="syncrun_list"),
    path("sync-runs/<int:pk>/", views.SyncRunView.as_view(), name="syncrun"),
    path(
        "sync-runs/<int:pk>/changelog/",
        ObjectChangeLogView.as_view(),
        name="syncrun_changelog",
        kwargs={"model": models.SyncRun},
    ),
]
