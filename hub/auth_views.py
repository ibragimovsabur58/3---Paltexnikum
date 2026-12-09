"""
Autentifikatsiya (FBV uslubida): login (faqat login + password) va rol aniqlash.

settings.py ga qo'shing:
    TIME_ZONE = "Asia/Tashkent"
    USE_TZ = True
    REST_FRAMEWORK = {
        ...
        "DEFAULT_THROTTLE_RATES": {"login": "5/min"},
    }
"""
from django.contrib.auth import authenticate, get_user_model
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken


class LoginRateThrottle(AnonRateThrottle):
    scope = "login"


# ==============================================================================
# YORDAMCHI FUNKSIYALAR
# ==============================================================================

def _has_related_profile(user, attr_name):
    """Foydalanuvchida bog'langan profil (teacher yoki student) borligini tekshiradi."""
    return getattr(user, attr_name, None) is not None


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


def user_payload(user, roles=None):
    roles = get_roles(user) if roles is None else roles
    return {
        "id": user.id,
        "username": user.get_username(),
        "role": roles[0] if roles else None,
        "roles": roles,
    }


def find_user_by_login(login_input):
    """Katta-kichik harfga e'tiborsiz qidiradi, lekin aniq moslikka ustunlik beradi."""
    User = get_user_model()
    field = User.USERNAME_FIELD
    qs = User.objects.filter(**{f"{field}__iexact": login_input})
    return qs.filter(**{field: login_input}).first() or qs.first()


def build_tokens_for_user(user, roles):
    """Access va refresh JWT tokenlarni yaratadi (payload'ga role yozadi)."""
    refresh = RefreshToken.for_user(user)
    if roles:
        refresh["role"] = roles[0]
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }


# ==============================================================================
# SERIALIZERLAR
# ==============================================================================

class LoginInputSerializer(serializers.Serializer):
    login = serializers.CharField(required=False, allow_blank=False, write_only=True)
    username = serializers.CharField(required=False, allow_blank=False, write_only=True)
    password = serializers.CharField(
        required=True, allow_blank=False, write_only=True, trim_whitespace=False
    )

    def validate(self, attrs):
        login = attrs.get("login") or attrs.get("username")
        if not login:
            raise serializers.ValidationError({"login": "Login yoki username yuborilishi kerak."})
        attrs["login"] = login.strip()
        if not attrs["login"]:
            raise serializers.ValidationError({"login": "Login bo'sh bo'lishi mumkin emas."})
        return attrs


class UserInfoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    role = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.CharField())


class LoginResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserInfoSerializer()


# ==============================================================================
# VIEW'LAR
# ==============================================================================

@extend_schema(
    tags=["Autentifikatsiya"],
    summary="Tizimga kirish (Login) [Rol: Mehmon]",
    description=(
        "Rol: Mehmon (tizimga kirmagan foydalanuvchi). `login` (katta-kichik "
        "harf farq qilmaydi) va `password` yuboriladi. Muvaffaqiyatli bo'lsa "
        "`access`, `refresh` tokenlar va foydalanuvchi roli "
        "(`admin`, `teacher`, `student`) qaytadi. Login yoki parol xato bo'lsa "
        "401, maydon bo'sh bo'lsa 400."
    ),
    request=LoginInputSerializer,
    responses={
        200: LoginResponseSerializer,
        400: OpenApiResponse(description="Maydonlar to'ldirilmagan"),
        401: OpenApiResponse(description="Login yoki parol noto'g'ri"),
        429: OpenApiResponse(description="So'rovlar soni oshib ketdi"),
    },
)
@api_view(["POST"])
@permission_classes([permissions.AllowAny])
@throttle_classes([LoginRateThrottle])
def login_view(request):
    """POST /api/auth/login/ — login + password orqali token olish."""
    serializer = LoginInputSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)

    raw_login = serializer.validated_data["login"]
    password = serializer.validated_data["password"]

    User = get_user_model()
    user_obj = find_user_by_login(raw_login)
    username = user_obj.get_username() if user_obj else raw_login

    # Faol bo'lmagan foydalanuvchi uchun ham authenticate() None qaytaradi
    user = authenticate(request, **{User.USERNAME_FIELD: username, "password": password})
    if user is None:
        return Response(
            {"detail": "Login yoki parol noto'g'ri."},
            status=status.HTTP_401_UNAUTHORIZED,
        )

    roles = get_roles(user)
    tokens = build_tokens_for_user(user, roles)
    return Response(
        {
            "access": tokens["access"],
            "refresh": tokens["refresh"],
            "user": user_payload(user, roles),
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
