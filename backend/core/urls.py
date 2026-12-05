from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r"papers", views.PaperViewSet, basename="paper")
router.register(r"notes", views.NoteViewSet, basename="note")

urlpatterns = [
    path("", include(router.urls)),
    path("papers/<int:pk>/status/", views.paper_status, name="paper-status"),
    path("query/", views.query_view, name="query"),
    path("query/history/", views.query_history_view, name="query-history"),
    path("me/", views.me_view, name="me"),
]
