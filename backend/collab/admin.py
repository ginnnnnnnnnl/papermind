"""
Site-admin moderation (advisor: "the admin needs to block some bad comments").
Django admin at /admin/ -> Comments: filter by reported/hidden, bulk hide/unhide.
"""
from django.contrib import admin
from django.db.models import Count, Q
from django.utils import timezone

from .models import (Collection, CollectionPaper, Comment, CommentReport, CommentVersion,
                     Membership, ResearchGroup)


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0


@admin.register(ResearchGroup)
class ResearchGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "created_by", "created_at")
    inlines = [MembershipInline]


class ReportedFilter(admin.SimpleListFilter):
    title, parameter_name = "open reports", "reported"

    def lookups(self, request, model_admin):
        return [("yes", "Has open reports")]

    def queryset(self, request, qs):
        return qs.filter(reports__resolved=False).distinct() if self.value() == "yes" else qs


class VersionInline(admin.TabularInline):
    model = CommentVersion
    extra = 0
    readonly_fields = ("number", "body", "edited_by", "created_at")
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False  # history is written by the app, never by hand


class ReportInline(admin.TabularInline):
    model = CommentReport
    extra = 0
    readonly_fields = ("reporter", "reason", "created_at")


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("id", "short_body", "author", "collection", "created_at",
                    "is_hidden", "open_reports")
    list_filter = (ReportedFilter, "is_hidden", "is_deleted", "is_question")
    search_fields = ("body", "author__username")
    readonly_fields = ("hidden_by", "hidden_at")
    inlines = [ReportInline, VersionInline]
    actions = ["hide_comments", "unhide_comments"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _open=Count("reports", filter=Q(reports__resolved=False)))

    @admin.display(ordering="_open")
    def open_reports(self, obj):
        return obj._open

    def short_body(self, obj):
        return obj.body[:60]

    @admin.action(description="Hide selected comments (block)")
    def hide_comments(self, request, qs):
        n = qs.update(is_hidden=True, hidden_by=request.user, hidden_at=timezone.now(),
                      hidden_reason="Hidden by site admin")
        CommentReport.objects.filter(comment__in=qs).update(resolved=True)
        self.message_user(request, f"Hid {n} comment(s).")

    @admin.action(description="Unhide selected comments")
    def unhide_comments(self, request, qs):
        self.message_user(request, f"Unhid {qs.update(is_hidden=False)} comment(s).")


admin.site.register([Collection, CollectionPaper])
