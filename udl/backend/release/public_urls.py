# WS4: the read-only API pilot apps use, in the shared content format. Mounted at /api/public/.
from django.urls import path

from . import public

urlpatterns = [
    path("documents/", public.DocumentsView.as_view(), name="public-documents"),
    path("documents/<str:doc_id>/in-force/", public.InForceView.as_view(), name="public-in-force"),
    path("documents/<str:doc_id>/manifest/", public.ManifestView.as_view(), name="public-manifest"),
    path("revisions/<int:pk>/", public.RevisionView.as_view(), name="public-revision"),
    path("revisions/<int:pk>/tree/", public.TreeView.as_view(), name="public-tree"),
    path("revisions/<int:pk>/nodes/<str:node_id>/", public.NodeView.as_view(), name="public-node"),
    path("revisions/<int:pk>/package.zip", public.PackageView.as_view(), name="public-package"),
    path("revisions/<int:pk>/rendition.pdf", public.RenditionView.as_view(), name="public-rendition"),
    path("annotations/classify/", public.ClassifyView.as_view(), name="public-classify"),
    path("events/", public.EventsView.as_view(), name="public-events"),
    path("resolve/", public.ResolveView.as_view(), name="public-resolve"),
    path("ack/", public.AckView.as_view(), name="public-ack"),
    path("packages/", public.PackagesView.as_view(), name="public-packages"),
    path("handoff/", public.HandoffView.as_view(), name="public-handoff"),
]
