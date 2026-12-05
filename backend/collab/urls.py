from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r"groups", views.GroupViewSet, basename="group")
router.register(r"collections", views.CollectionViewSet, basename="collection")
router.register(r"comments", views.CommentViewSet, basename="comment")

urlpatterns = router.urls
