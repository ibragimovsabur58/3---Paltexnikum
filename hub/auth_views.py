from django.contrib.auth import authenticate, get_user_model
from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken


def _collect_user_roles(user) -> list[str]:
    roles: list[str] = []

    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        roles.append("admin")

    for profile_attr, role_name in (("teacher", "teacher"), ("student", "student")):
        try:
            if getattr(user, profile_attr, None) is not None:
                roles.append(role_name)
        except ObjectDoesNotExist:
            continue

    return roles


get_roles = _collect_user_roles


def _serialize_account(user, roles: list[str] | None = None) -> dict:
    resolved_roles = get_roles(user) if roles is None else roles
    return {
        "id": user.pk,
        "username": user.get_username(),
        "role": resolved_roles[0] if resolved_roles else None,
        "roles": resolved_roles,
    }


def _issue_jwt_pair(user, roles: list[str]) -> dict[str, str]:
    token_bundle = RefreshToken.for_user(user)
    if roles:
        token_bundle["role"] = roles[0]
    return {
        "refresh": str(token_bundle),
        "access": str(token_bundle.access_token),
    }


def _resolve_username_case_insensitive(raw_identifier: str) -> str:
    cleaned = raw_identifier.strip()
    if not cleaned:
        return cleaned

    model_cls = get_user_model()
    username_field = model_cls.USERNAME_FIELD
    matches = model_cls.objects.filter(**{f"{username_field}__iexact": cleaned})
    exact = matches.filter(**{username_field: cleaned}).first()
    chosen = exact or matches.first()
    return chosen.get_username() if chosen is not None else cleaned


class CredentialsSerializer(serializers.Serializer):
    login = serializers.CharField(required=True, allow_blank=False, write_only=True)
    password = serializers.CharField(
        required=True,
        allow_blank=False,
        write_only=True,
        trim_whitespace=False,
    )


class AccountSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    role = serializers.CharField(allow_null=True)
    roles = serializers.ListField(child=serializers.CharField())


class TokenSessionSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user = AccountSummarySerializer()


class LoginApi(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    serializer_class = CredentialsSerializer

    @extend_schema(
        tags=["Autentifikatsiya"],
        summary="Tizimga kirish (Login) [Rol: Mehmon]",
        description="`login` va `password` yuboriladi; JWT tokenlar va foydalanuvchi roli qaytariladi.",
        request=CredentialsSerializer,
        responses={
            200: TokenSessionSerializer,
            400: OpenApiResponse(description="Maydonlar noto'g'ri to'ldirilgan"),
            401: OpenApiResponse(description="Login yoki parol noto'g'ri"),
        },
    )
    def post(self, request):
        form = CredentialsSerializer(data=request.data)
        form.is_valid(raise_exception=True)

        username_value = _resolve_username_case_insensitive(form.validated_data["login"])
        password_value = form.validated_data["password"]

        model_cls = get_user_model()
        account = authenticate(
            request=request,
            **{model_cls.USERNAME_FIELD: username_value, "password": password_value},
        )

        if account is None or not getattr(account, "is_active", True):
            return Response(
                {"detail": "Login yoki parol noto'g'ri."},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        roles = get_roles(account)
        tokens = _issue_jwt_pair(account, roles)

        return Response(
            {
                "access": tokens["access"],
                "refresh": tokens["refresh"],
                "user": _serialize_account(account, roles),
            },
            status=status.HTTP_200_OK,
        )


@extend_schema(
    tags=["Autentifikatsiya"],
    summary="Joriy foydalanuvchi ma'lumoti [Rol: Autentifikatsiyalangan]",
    description="Token egasining ID, username va rollarini qaytaradi.",
    responses={200: AccountSummarySerializer},
)
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def role_view(request):
    return Response(_serialize_account(request.user), status=status.HTTP_200_OK)