from django.contrib import admin

from .models import Chunk, Note, Paper, QueryLog, Summary, Tag, Profile


@admin.register(Paper)
class PaperAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "user", "status", "attempts", "uploaded_at")
    list_filter = ("status",)
    search_fields = ("title", "user__username")


@admin.register(QueryLog)
class QueryLogAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "question", "created_at")


admin.site.register([Chunk, Note, Summary, Tag])


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "display_name", "affiliation", "updated_at")
    search_fields = ("user__username", "display_name", "affiliation")
