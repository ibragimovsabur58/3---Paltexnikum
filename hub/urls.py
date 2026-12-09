"""
App urls. Asosiy loyihaning urls.py ida shunday ulang:

    from django.conf import settings
    from django.conf.urls.static import static
    from django.contrib import admin
    from django.urls import include, path
    from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

    urlpatterns = [
        path("admin/", admin.site.urls),
        path("api/", include("APP_NOMI.urls")),   # APP_NOMI = shu fayl turgan papka nomi
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
"""
from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .auth_views import LoginApi, role_view
from .views import (
    AnnouncementViewSet, AssignmentViewSet, AttendanceViewSet, BookViewSet,
    ChangePasswordView, ChatViewSet, DashboardView, GoalViewSet, GradeViewSet,
    LessonViewSet, MeView, NotificationViewSet, RatingView, SearchView,
    SettingsView,
)

router = DefaultRouter()
router.register("attendance", AttendanceViewSet, basename="attendance")
router.register("grades", GradeViewSet, basename="grades")
router.register("assignments", AssignmentViewSet, basename="assignments")
router.register("schedule", LessonViewSet, basename="schedule")
router.register("chat", ChatViewSet, basename="chat")
router.register("goals", GoalViewSet, basename="goals")
router.register("announcements", AnnouncementViewSet, basename="announcements")
router.register("notifications", NotificationViewSet, basename="notifications")
router.register("books", BookViewSet, basename="books")

urlpatterns = [
    # Autentifikatsiya
    path("auth/login/", LoginApi.as_view(), name="token_obtain_pair"),
    path("auth/me/", role_view, name="me-role"),
    path("auth/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    # Talaba
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("me/", MeView.as_view(), name="me"),
    path("rating/", RatingView.as_view(), name="rating"),
    path("search/", SearchView.as_view(), name="search"),
    # Sozlamalar
    path("settings/", SettingsView.as_view(), name="settings"),
    path("settings/change-password/", ChangePasswordView.as_view(), name="change-password"),
    path("", include(router.urls)),
]