from django.urls import path
from rest_framework.routers import DefaultRouter

from . import accounts, views

router = DefaultRouter()
router.register("documents", views.DocumentViewSet, basename="document")

urlpatterns = [
    path("auth/me/", views.MeView.as_view(), name="auth-me"),
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("auth/demo/", views.DemoAccessView.as_view(), name="auth-demo"),
    path("auth/demo/unlock/", views.DemoUnlockView.as_view(), name="auth-demo-unlock"),
    path("users/", views.UserListView.as_view(), name="user-list"),
    path("accounts/", accounts.AccountsView.as_view(), name="accounts"),
    path("accounts/<int:pk>/", accounts.AccountView.as_view(), name="account"),
    path("accounts/<int:pk>/password/", accounts.AccountPasswordView.as_view(), name="account-password"),
    path("demo-access/", accounts.DemoSettingView.as_view(), name="demo-access"),
    path("revisions/<int:pk>/", views.RevisionDetailView.as_view(), name="revision-detail"),
    *router.urls,
]
