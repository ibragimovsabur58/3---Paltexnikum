"""
Autentifikatsiya: login (login yoki username bilan), rol aniqlash.
"""
from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView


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
        "full_name": user.get_full_name(),
        "role": roles[0] if roles else None,
        "roles": roles,
    }


def resolve_username(login):
    """
    Katta-kichik harfga e'tiborsiz username qidiradi ("AZIZBEK" -> "azizbek").
    Mos keluvchi foydalanuvchi topilsa, uning bazadagi aniq username'i qaytariladi.
    """
    User = get_user_model()
    user = User.objects.filter(**{f"{User.USERNAME_FIELD}__iexact": login}).first()
    return user.get_username() if user else login


class LoginSerializer(TokenObtainPairSerializer):
    default_error_messages = {"no_active_account": "Login yoki parol noto'g'ri."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # `login` va `username` ikkalasi ham qabul qilinadi (bir xil ma'noda)
        self.fields[self.username_field].required = False
        self.fields["login"] = serializers.CharField(write_only=True, required=False)

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        roles = get_roles(user)
        if roles:
            token["role"] = roles[0]
        return token

    def validate(self, attrs):
        login = str(
            attrs.pop("login", "") or attrs.get(self.username_field) or ""
        ).strip()
        if not login:
            raise serializers.ValidationError(
                {"login": "Login (username) kiritilishi shart."}
            )
        attrs[self.username_field] = resolve_username(login)
        data = super().validate(attrs)
        data["user"] = user_payload(self.user)
        return data


class UserInfoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    full_name = serializers.CharField()
    role = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.CharField())


class LoginResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = UserInfoSerializer()


class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer

    @extend_schema(
        tags=["Autentifikatsiya"],
        summary="Tizimga kirish (Login) [Rol: Mehmon]",
        description=(
            "Rol: Mehmon (tizimga kirmagan foydalanuvchi). Login maydoni `login` "
            "yoki `username` deb yuboriladi (ikkalasi bir xil, katta-kichik harf "
            "farq qilmaydi) va `password`. Muvaffaqiyatli bo'lsa `access` (2 soat), "
            "`refresh` (7 kun) tokenlar va foydalanuvchi roli (`admin`, `teacher`, "
            "`student`) qaytadi. Login yoki parol xato bo'lsa 401, maydon bo'sh "
            "bo'lsa 400."
        ),
        responses={200: LoginResponseSerializer},
    )
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class RoleView(APIView):
    """GET /api/auth/me/ — kim kirgan va roli nima."""
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        tags=["Autentifikatsiya"],
        summary="Men kimman? (rolni aniqlash) [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Token egasining ID, username, "
            "ism-familiyasi va roli. Frontend qaysi sahifani ko'rsatishni shu "
            "orqali hal qiladi."
        ),
        responses={200: UserInfoSerializer},
    )
    def get(self, request):
        return Response(user_payload(request.user))