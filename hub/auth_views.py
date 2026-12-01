"""
Autentifikatsiya (FBV uslubida): login (yoki username) + password orqali kirish, rol aniqlash.
"""
from django.contrib.auth import authenticate, get_user_model
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken


def _has_related_profile(user, attr_name):
    """Foydalanuvchida bog'langan profil (masalan, student yoki teacher) borligini xavfsiz tekshiradi."""
    try:
        return getattr(user, attr_name, None) is not None
    except Exception:
        return False


def get_roles(user):
    """Asosiy rol birinchi turadi: admin > teacher > student."""
    roles = []
    if user.is_staff or user.is_superuser:
        roles.append("admin")
    if _has_related_profile(user, "teacher"):
        roles.append("teacher")
    if _has_related_profile(user, "student"):
        roles.append("student")
    return roles


def user_payload(user):
    roles = get_roles(user)
    return {
        "id": user.id,
        "username": user.get_username(),
        "role": roles[0] if roles else None,
        "roles": roles,
    }


def resolve_username(login_input):
    """
    Katta-kichik harfga e'tiborsiz username qidiradi ("AZIZBEK" -> "azizbek").
    Mos keluvchi foydalanuvchi topilsa, uning bazadagi aniq username'i qaytariladi.
    """
    User = get_user_model()
    user = User.objects.filter(**{f"{User.USERNAME_FIELD}__iexact": login_input}).first()
    return user.get_username() if user else login_input


def build_tokens_for_user(user):
    """Foydalanuvchi uchun access va refresh JWT tokenlarni yaratadi (payload'ga role yozadi)."""
    refresh = RefreshToken.for_user(user)
    roles = get_roles(user)
    if roles:
        refresh["role"] = roles[0]
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


class LoginInputSerializer(serializers.Serializer):
    login = serializers.CharField(required=False, allow_blank=True, write_only=True)
    password = serializers.CharField(required=True, allow_blank=False, write_only=True)


class UserInfoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    role = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.CharField())


class LoginInputSerializer(serializers.Serializer):
    login = serializers.CharField(required=True, allow_blank=False, write_only=True)
    password = serializers.CharField(required=True, allow_blank=False, write_only=True)


class LoginResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserInfoSerializer()


@extend_schema(
    tags=["Autentifikatsiya"],
    summary="Tizimga kirish (Login) [Rol: Mehmon]",
    description=(
        "Rol: Mehmon (tizimga kirmagan foydalanuvchi). `login` (katta-kichik "
        "harf farq qilmaydi) va `password` yuboriladi. Muvaffaqiyatli bo'lsa "
        "`access` (2 soat), `refresh` (7 kun) tokenlar va foydalanuvchi roli "
        "(`admin`, `teacher`, `student`) qaytadi. Login yoki parol xato bo'lsa "
        "401, maydon bo'sh bo'lsa 400."
    ),
    request=LoginInputSerializer,
    responses={200: LoginResponseSerializer},
)
@api_view(["POST"])
@permission_classes([permissions.AllowAny])
def login_view(request):
    """POST /api/auth/login/ — login + password orqali token olish."""
    serializer = LoginInputSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    raw_login = serializer.validated_data["login"].strip()
    password = serializer.validated_data["password"]

    if not raw_login:
        return Response(
            {"login": ["Login kiritilishi shart."]},
            status=status.HTTP_400_BAD_REQUEST,
        )

    User = get_user_model()
    user_obj = User.objects.filter(**{f"{User.USERNAME_FIELD}__iexact": raw_login}).first()
    if user_obj and not user_obj.is_active:
        return Response(
            {"detail": "Foydalanuvchi faol emas."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    username = user_obj.get_username() if user_obj else raw_login
    user = authenticate(request, **{User.USERNAME_FIELD: username, "password": password})

    if user is None:
        return Response(
            {"detail": "Login yoki parol noto'g'ri."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    tokens = build_tokens_for_user(user)
    return Response(
        {
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "user": user_payload(user),
        },
        status=status.HTTP_200_OK,
    )

@extend_schema(
    tags=["Autentifikatsiya"],
    summary="Men kimman? (rolni aniqlash) [Rol: Tizimga kirgan foydalanuvchi]",
    description=(
        "Rol: Tizimga kirgan foydalanuvchi. Token egasining ID, username va "
        "roli. Frontend qaysi sahifani ko'rsatishni shu orqali hal qiladi."
    ),
    responses={200: UserInfoSerializer},
)
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def role_view(request):
    """GET /api/auth/me/ — kim kirgan va roli nima."""
    return Response(user_payload(request.user), status=status.HTTP_200_OK)