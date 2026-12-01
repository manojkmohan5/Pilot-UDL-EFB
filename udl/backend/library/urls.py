# WS2 (OL): library, reader, organize, search. Mounted at /api/library/.
from django.urls import path

from . import views

urlpatterns = [
    path("revisions/<int:pk>/tree/", views.RevisionTreeView.as_view(), name="library-tree"),
    path("revisions/<int:pk>/topics/<str:node_id>/", views.TopicView.as_view(), name="library-topic"),
    path("revisions/<int:pk>/pdf/", views.RevisionPdfView.as_view(), name="library-pdf"),
    path("revisions/<int:pk>/xml/", views.RevisionXmlView.as_view(), name="library-xml"),
    path("search/", views.SearchView.as_view(), name="library-search"),
    path("documents/<str:doc_id>/details/", views.DocumentDetailsView.as_view(), name="library-details"),
]
