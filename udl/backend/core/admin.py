from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .audit import Action, record
from .models import ApiToken, AuditEvent, Document, Revision, User


class ViewOnly:
    """Shown, never changed here: changes go through the app, where the role rules apply and
    every change is audited."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "first_name", "last_name", "role", "department", "is_active")
    list_filter = ("role", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (("United Document Library", {"fields": ("role", "department", "ssi_cleared")}),)
    add_fieldsets = BaseUserAdmin.add_fieldsets + (("United Document Library", {"fields": ("role", "department")}),)

    # Accounts, passwords and SSI clearance are the super admin's, on Accounts and access, where every
    # change is checked and audited. Administrators may look here, not change anything.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Document)
class DocumentAdmin(ViewOnly, admin.ModelAdmin):
    list_display = ("doc_id", "title", "doc_type", "applicability", "owner_department", "owner_contact", "format", "ssi")
    list_filter = ("doc_type", "format", "ssi")
    search_fields = ("doc_id", "title")


@admin.register(Revision)
class RevisionAdmin(ViewOnly, admin.ModelAdmin):
    list_display = ("__str__", "status", "state", "source", "effective_date", "pdf_pages", "author", "created_at")
    list_filter = ("status", "source", "document__doc_type")
    search_fields = ("document__doc_id",)
    readonly_fields = ("counts", "outline", "content_version", "created_at")


@admin.register(ApiToken)
class ApiTokenAdmin(admin.ModelAdmin):
    """Tokens are issued with `manage.py create_token` or the API, never typed in here. A token
    can be switched off here, once and on the record; what it may do never changes."""

    list_display = ("name", "kind", "is_active", "created_at", "created_by", "last_used_at")
    list_filter = ("kind", "is_active")
    fields = ("name", "kind", "is_active", "token_hash", "created_at", "created_by", "last_used_at")

    def get_readonly_fields(self, request, obj=None):
        fixed = ("name", "kind", "token_hash", "created_at", "created_by", "last_used_at")
        return fixed if obj is None or obj.is_active else (*fixed, "is_active")  # off stays off

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if change and "is_active" in form.changed_data and not obj.is_active:
            record(Action.TOKEN_DEACTIVATED, actor=request.user, detail=f"{obj} (admin)")


@admin.register(AuditEvent)
class AuditEventAdmin(ViewOnly, admin.ModelAdmin):
    """Read-only: the audit trail is append-only by design."""

    list_display = ("at", "actor", "action", "doc_id", "revision_number", "node_id", "detail")
    list_filter = ("action",)
    search_fields = ("doc_id", "detail")
