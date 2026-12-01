# WS4: publishing, distribution, audit. Mounted at /api/release/ (signed-in screens).
from django.urls import path

from . import views

urlpatterns = [
    path("approved/", views.ApprovedView.as_view(), name="release-approved"),
    path("revisions/<int:pk>/publish/", views.PublishView.as_view(), name="release-publish"),
    path("releases/", views.ReleasesView.as_view(), name="release-releases"),
    path("effective/", views.EffectiveView.as_view(), name="release-effective"),
    path("consumers/", views.ConsumersView.as_view(), name="release-consumers"),
    path("consumers/<int:pk>/release/", views.ReleasePackagesView.as_view(), name="release-consumer-release"),
    path("consumers/<int:pk>/deactivate/", views.DeactivateView.as_view(), name="release-consumer-deactivate"),
    path("consumers/<int:pk>/simulate-pull/", views.SimulatePullView.as_view(), name="release-consumer-pull"),
    path("pickup/", views.PickupView.as_view(), name="release-pickup"),
    path("distribution/", views.DistributionView.as_view(), name="release-distribution"),
    path("samples/", views.SamplesView.as_view(), name="release-samples"),
    path("audit/", views.AuditView.as_view(), name="release-audit"),
    path("audit/actions/", views.AuditActionsView.as_view(), name="release-audit-actions"),
]
