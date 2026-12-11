"""
Talaba va umumiy API'lar.

settings.py -> REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] ga qo'shing:
    "password_change": "5/hour",
    "chat": "30/min",
"""
from datetime import timedelta
from datetime import date
from .sections import HasTeacherProfile
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.db.models import ProtectedError, Q
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.views import APIView
from django.contrib.auth.models import User

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from .sections import IsAdminRole

from .auth_views import get_roles
from .models import (
    Announcement,
    Assignment,
    Attendance,
    Book,
    ChatMessage,
    Goal,
    Grade,
    Group,
    Lesson,
    Notification,
    Student,
    Subject,
    Submission,
    UserSettings,
    Teacher,
)
from .serializers import (
    AnnouncementSerializer,
    AssignmentSerializer,
    AttendanceSerializer,
    BookSerializer,
    ChatMessageSerializer,
    GoalSerializer,
    GradeSerializer,
    LessonSerializer,
    NotificationSerializer,
    ProfileUpdateSerializer,
    StudentSerializer,
    SubmissionSerializer,
    UserSettingsSerializer,
)
CHAT_HISTORY_LIMIT = 100
RATING_TOP = 20

ATTENDANCE_STATUSES = ("present", "absent", "late")


# ==============================================================================
# RUXSATLAR, THROTTLE VA YORDAMCHI FUNKSIYALAR
# ==============================================================================

class HasStudentProfile(permissions.IsAuthenticated):
    """Rol: Talaba — faqat Student profiliga ega foydalanuvchilar uchun."""
    def has_permission(self, request, view):
        return super().has_permission(request, view) and hasattr(request.user, "student")


class PasswordChangeThrottle(UserRateThrottle):
    scope = "password_change"


class ChatThrottle(UserRateThrottle):
    scope = "chat"


def parse_positive_int(value, field_name):
    """Query parametrni musbat butun songa o'tkazadi."""
    try:
        num = int(value)
        if num <= 0:
            raise ValueError
        return num
    except (ValueError, TypeError):
        raise ValidationError({field_name: "Musbat butun son bo'lishi kerak."})


def _full_name(user):
    return user.get_full_name() or user.get_username()


def attendance_summary(student):
    """Talabaning umumiy davomat statistikasini hisoblaydi."""
    c = Attendance.objects.filter(student=student).aggregate(
        present=Count("id", filter=Q(status="present")),
        absent=Count("id", filter=Q(status="absent")),
        late=Count("id", filter=Q(status="late")),
        total=Count("id"),
    )
    percent = round(c["present"] / c["total"] * 100) if c["total"] else 0
    return {
        "percent": percent,
        "keldi": c["present"],
        "qoldirilgan": c["absent"],
        "kechikish": c["late"],
        "total": c["total"],
    }


def submitted_ids_for(student):
    """Talaba topshirgan vazifalar ID lari (AssignmentSerializer N+1 oldini oladi)."""
    return set(
        Submission.objects.filter(student=student).values_list("assignment_id", flat=True)
    )


def visible_announcements(user):
    """Talaba faqat umumiy va o'z guruhining e'lonlarini ko'radi."""
    qs = Announcement.objects.select_related("author", "group")
    student = getattr(user, "student", None)
    if student is not None:
        qs = qs.filter(Q(group__isnull=True) | Q(group=student.group))
    return qs


# ==============================================================================
# 1-BO'LIM: TALABA UCHUN API'LAR (Rol: Talaba -> HasStudentProfile)
# ==============================================================================

# ----------------------------------------------------------
# 1.1 BOSH SAHIFA API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema(
    tags=["Bosh sahifa"],
    summary="Bosh sahifa ma'lumotlari [Rol: Talaba]",
    description=(
        "Rol: Talaba. Talabaning bosh sahifasi uchun kerakli barcha ma'lumotlarni "
        "qaytaradi: salomlashuv, profil ma'lumotlari, umumiy statistika (davomat "
        "foizi, o'rtacha baho, fanlar soni, bajarilmagan topshiriqlar soni), "
        "davomat xulosasi, so'nggi 5 ta baho, yaqinlashayotgan 4 ta topshiriq "
        "va so'nggi 3 ta e'lon."
    ),
    responses={200: serializers.DictField()},
)
class DashboardView(APIView):
    permission_classes = [HasStudentProfile]

    def get(self, request):
        student = Student.objects.select_related("user", "group").get(user=request.user)
        ctx = {"request": request}
        today = timezone.localdate()

        summary = attendance_summary(student)
        avg = Grade.objects.filter(student=student).aggregate(a=Avg("score"))["a"] or 0

        pending = Assignment.objects.filter(
            group=student.group, due_date__gte=today
        ).exclude(submissions__student=student)

        return Response({
            "greeting": {
                "full_name": _full_name(request.user),
                "quote": (
                    "Bilim — kelajak sari yo'l. Bugungi kichik "
                    "harakatlar ertangi katta natijalarni beradi!"
                ),
            },
            "profile": StudentSerializer(student, context=ctx).data,
            "stats": {
                "attendance_percent": summary["percent"],
                "average_grade": round(avg, 1),
                "subjects_count": Subject.objects.filter(groups=student.group).count(),
                "pending_assignments": pending.count(),
            },
            "attendance": summary,
            "recent_grades": GradeSerializer(
                Grade.objects.filter(student=student).select_related("subject")[:5],
                many=True,
            ).data,
            "upcoming_assignments": AssignmentSerializer(
                pending.select_related("subject")[:4],
                many=True,
                # pending ro'yxatdagilarning hammasi topshirilmagan
                context={**ctx, "submitted_ids": set()},
            ).data,
            "announcements": AnnouncementSerializer(
                visible_announcements(request.user)[:3], many=True
            ).data,
            "daily_message": "Bugun ham o'zingizdan eng yaxshisini bering!",
        })


# ----------------------------------------------------------
# 1.2 PROFIL API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    get=extend_schema(
        tags=["Profil"],
        summary="Profil ma'lumotlarini olish [Rol: Talaba]",
        description=(
            "Rol: Talaba. Tizimga kirgan talabaning shaxsiy ma'lumotlarini "
            "(ism-familiya, guruh va boshqa profil maydonlari) qaytaradi."
        ),
        responses={200: StudentSerializer},
    ),
    patch=extend_schema(
        tags=["Profil"],
        summary="Profilni yangilash [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaga o'z profilidagi ruxsat etilgan shaxsiy "
            "ma'lumotlarni qisman o'zgartirish imkonini beradi."
        ),
        request=ProfileUpdateSerializer,
        responses={200: StudentSerializer},
    ),
)
class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def _serialize_user(self, request):
        user = request.user
        if hasattr(user, "student") and user.student is not None:
            data = StudentSerializer(user.student, context={"request": request}).data
            data["first_name"] = user.first_name
            data["last_name"] = user.last_name
            data["username"] = user.username
            data["roles"] = get_roles(user)
            return data

        roles = get_roles(user)
        return {
            "id": user.id,
            "username": user.username,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "full_name": f"{user.first_name} {user.last_name}".strip() or user.username,
            "role": roles[0] if roles else None,
            "roles": roles,
            "avatar": None,
        }

    def get(self, request):
        return Response(self._serialize_user(request), status=status.HTTP_200_OK)

    def patch(self, request):
        user = request.user
        if hasattr(user, "student") and user.student is not None:
            s = ProfileUpdateSerializer(
                user.student, data=request.data, partial=True, context={"request": request}
            )
            s.is_valid(raise_exception=True)
            s.save()
            return Response(self._serialize_user(request), status=status.HTTP_200_OK)

        changed = []
        for field in ("first_name", "last_name"):
            if field in request.data:
                setattr(user, field, str(request.data[field]).strip()[:150])
                changed.append(field)
        if changed:
            user.save(update_fields=changed)

        return Response(self._serialize_user(request), status=status.HTTP_200_OK)


# ----------------------------------------------------------
# 1.3 DAVOMAT API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Davomat"],
        summary="Davomatlar ro'yxati [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning barcha davomat yozuvlarini fanlar kesimida "
            "qaytaradi (kelgan, kelmagan va kechikkan kunlar)."
        ),
    ),
)
class AttendanceViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AttendanceSerializer
    permission_classes = [HasStudentProfile]

    def get_queryset(self):
        return Attendance.objects.filter(
            student=self.request.user.student
        ).select_related("subject")

    @extend_schema(
        tags=["Davomat"],
        summary="Davomat statistikasi [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning umumiy davomat foizi, kelgan kunlar, "
            "qoldirilgan kunlar va kechikishlar sonini qaytaradi."
        ),
        responses={200: serializers.DictField()},
    )
    @action(detail=False)
    def summary(self, request):
        return Response(attendance_summary(request.user.student))

    @extend_schema(
        tags=["Davomat"],
        summary="Davomat fanlar kesimida [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning davomat ko'rsatkichlarini har bir fan "
            "bo'yicha alohida hisoblab qaytaradi."
        ),
        responses={200: serializers.ListField(child=serializers.DictField())},
    )
    @action(detail=False, url_path="by-subject")
    def by_subject(self, request):
        student = request.user.student
        subjects = Subject.objects.filter(groups=student.group)
        grouped_counts = {
            row["subject_id"]: row
            for row in Attendance.objects.filter(student=student, subject__in=subjects)
            .order_by()
            .values("subject_id")
            .annotate(
                present=Count("id", filter=Q(status="present")),
                absent=Count("id", filter=Q(status="absent")),
                late=Count("id", filter=Q(status="late")),
                total=Count("id"),
            )
        }

        empty = {"present": 0, "absent": 0, "late": 0, "total": 0}
        result = []
        for subj in subjects:
            c = grouped_counts.get(subj.id, empty)
            percent = round(c["present"] / c["total"] * 100) if c["total"] else 0
            result.append({
                "subject_id": subj.id,
                "subject_name": subj.name,
                "percent": percent,
                "keldi": c["present"],
                "qoldirilgan": c["absent"],
                "kechikish": c["late"],
                "total": c["total"],
            })
        return Response(result)

    @extend_schema(
        tags=["Davomat"],
        summary="Davomat kalendari [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning davomat yozuvlarini kalendar tartibida "
            "(sana bo'yicha) qaytaradi."
        ),
    )
    @action(detail=False)
    def calendar(self, request):
        qs = self.get_queryset().order_by("-date")
        return Response(self.get_serializer(qs, many=True).data)


# ----------------------------------------------------------
# 1.4 BAHOLAR API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Baholar"],
        summary="Baholar ro'yxati [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning barcha fanlardan olgan baholarini qaytaradi. "
            "Ixtiyoriy ?subject=<id> parametri orqali ma'lum bir fan baholarini "
            "filtrlash mumkin."
        ),
    ),
)
class GradeViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = GradeSerializer
    permission_classes = [HasStudentProfile]

    def get_queryset(self):
        qs = Grade.objects.filter(student=self.request.user.student).select_related("subject")
        subject = self.request.query_params.get("subject")
        if subject:
            qs = qs.filter(subject_id=parse_positive_int(subject, "subject"))
        return qs


# ----------------------------------------------------------
# 1.5 TOPSHIRIQLAR API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Topshiriqlar"],
        summary="Topshiriqlar ro'yxati [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning guruhiga biriktirilgan barcha "
            "topshiriqlarni qaytaradi."
        ),
    ),
    retrieve=extend_schema(
        tags=["Topshiriqlar"],
        summary="Bitta topshiriq haqida ma'lumot [Rol: Talaba]",
        description=(
            "Rol: Talaba. Tanlangan topshiriqning batafsil ma'lumotlarini "
            "qaytaradi."
        ),
    ),
)
class AssignmentViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = AssignmentSerializer
    permission_classes = [HasStudentProfile]

    def get_queryset(self):
        return Assignment.objects.filter(
            group=self.request.user.student.group
        ).select_related("subject")

    def get_serializer_context(self):
        ctx = super().get_serializer_context()
        if not getattr(self, "swagger_fake_view", False):
            ctx["submitted_ids"] = submitted_ids_for(self.request.user.student)
        return ctx

    @extend_schema(
        tags=["Topshiriqlar"],
        summary="Topshiriqni yuborish [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talaba tanlangan topshiriq uchun fayl (file) yoki "
            "izoh (comment) yuborishi mumkin (kamida bittasi bo'lishi shart). "
            "Oldin yuborilgan bo'lsa yangilanadi, aks holda yangi yozuv yaratiladi. "
            "Baholangan topshiriqni qayta yuborib bo'lmaydi."
        ),
        request=SubmissionSerializer,
        responses={200: SubmissionSerializer, 201: SubmissionSerializer},
    )
    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        assignment = self.get_object()  # faqat o'z guruhining vazifasi
        student = request.user.student
        existing = Submission.objects.filter(assignment=assignment, student=student).first()

        if existing and existing.score is not None:
            return Response(
                {"detail": "Baholangan topshiriqni qayta yuborib bo'lmaydi."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Serializer fayl kengaytmasi va hajmini tekshiradi
        s = SubmissionSerializer(
            existing, data=request.data, partial=existing is not None,
            context={"request": request},
        )
        s.is_valid(raise_exception=True)
        s.save(assignment=assignment, student=student, submitted_at=timezone.now())

        return Response(
            {"detail": "Topshirildi", **s.data},
            status=status.HTTP_200_OK if existing else status.HTTP_201_CREATED,
        )


# ----------------------------------------------------------
# 1.6 DARS JADVALI API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Dars jadvali"],
        summary="Dars jadvali [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning guruhiga tegishli dars jadvalini qaytaradi. "
            "Ixtiyoriy ?weekday=<kun> parametri orqali hafta kuni bo'yicha "
            "filtrlash mumkin."
        ),
    ),
)
class LessonViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = LessonSerializer
    permission_classes = [HasStudentProfile]

    def _base(self):
        return Lesson.objects.filter(
            group=self.request.user.student.group
        ).select_related("subject__teacher__user")

    def get_queryset(self):
        qs = self._base()
        day = self.request.query_params.get("weekday")
        if day:
            weekday = parse_positive_int(day, "weekday")
            if weekday > 7:
                raise ValidationError({"weekday": "1 dan 7 gacha bo'lishi kerak."})
            qs = qs.filter(weekday=weekday)
        return qs

    @extend_schema(
        tags=["Dars jadvali"],
        summary="Bugungi darslar [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning bugungi kun uchun belgilangan darslarini "
            "qaytaradi."
        ),
    )
    @action(detail=False)
    def today(self, request):
        qs = self._base().filter(
            weekday=timezone.localdate().isoweekday()
        ).order_by("start_time")
        return Response(self.get_serializer(qs, many=True).data)

    @extend_schema(
        tags=["Dars jadvali"],
        summary="Keyingi dars [Rol: Talaba]",
        description=(
            "Rol: Talaba. Hozirgi vaqtdan boshlab kelgusi 8 kun ichidagi eng "
            "birinchi navbatdagi darsni (sanasi bilan birga) qaytaradi."
        ),
    )
    @action(detail=False)
    def next(self, request):
        now = timezone.localtime()
        base = self._base().order_by("start_time")
        for offset in range(8):
            day = now + timedelta(days=offset)
            lessons = base.filter(weekday=day.isoweekday())
            if offset == 0:
                lessons = lessons.filter(start_time__gt=now.time())
            lesson = lessons.first()
            if lesson:
                data = self.get_serializer(lesson).data
                data["date"] = day.date().isoformat()
                return Response(data)
        return Response({"detail": "Keyingi dars topilmadi."}, status=status.HTTP_404_NOT_FOUND)

    @extend_schema(
        tags=["Dars jadvali"],
        summary="Haftalik dars jadvali [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning to'liq haftalik dars jadvalini hafta "
            "kuni va boshlanish vaqti bo'yicha tartiblab qaytaradi."
        ),
    )
    @action(detail=False)
    def week(self, request):
        qs = self._base().order_by("weekday", "start_time")
        return Response(self.get_serializer(qs, many=True).data)


# ----------------------------------------------------------
# 1.7 REYTING API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema(
    tags=["Reyting"],
    summary="Talabalar reytingi [Rol: Talaba]",
    description=(
        "Rol: Talaba. Bahosi bor talabalarning o'rtacha baholari asosida reytingni "
        "qaytaradi (teng ballarga bir xil o'rin beriladi): talabaning o'z o'rni "
        "(my_rank) va eng yuqori natijaga ega 20 nafar talaba (top). "
        "?scope=group yuborilsa, faqat o'z guruhi ichidagi reyting hisoblanadi."
    ),
    responses={200: serializers.DictField()},
)
class RatingView(APIView):
    permission_classes = [HasStudentProfile]

    def get(self, request):
        me = request.user.student
        scope = request.query_params.get("scope", "all")
        if scope not in ("all", "group"):
            raise ValidationError({"scope": "all yoki group bo'lishi kerak."})

        qs = (
            Student.objects.select_related("user")
            .annotate(avg=Avg("grades__score"), grades_count=Count("grades"))
            .filter(grades_count__gt=0)  # bahosi yo'q talabalar reytingga kirmaydi
            .order_by("-avg", "-grades_count", "id")
        )
        if scope == "group":
            qs = qs.filter(group=me.group)

        top, my_row, prev_avg, prev_rank = [], None, None, 0
        for position, s in enumerate(qs, start=1):
            avg = round(s.avg, 2)
            rank = prev_rank if avg == prev_avg else position
            prev_avg, prev_rank = avg, rank
            row = {
                "rank": rank,
                "full_name": _full_name(s.user),
                "average": avg,
                "is_me": s.pk == me.pk,
            }
            if row["is_me"]:
                my_row = row
            if len(top) < RATING_TOP:
                top.append(row)

        return Response({
            "scope": scope,
            "my_rank": my_row["rank"] if my_row else None,
            "my_average": my_row["average"] if my_row else None,
            "top": top,
        })


# ----------------------------------------------------------
# 1.8 GURUH CHATI API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Guruh chati"],
        summary="Guruh xabarlarini olish [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning o'z guruhiga tegishli oxirgi 100 ta chat "
            "xabarini (eskidan yangiga) qaytaradi."
        ),
    ),
    create=extend_schema(
        tags=["Guruh chati"],
        summary="Yangi xabar yuborish [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaga o'z guruh chatiga yangi xabar yuborish "
            "imkonini beradi (daqiqasiga 30 tagacha)."
        ),
    ),
)
class ChatViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = ChatMessageSerializer
    permission_classes = [HasStudentProfile]

    def get_throttles(self):
        if self.action == "create":
            return [ChatThrottle()]
        return super().get_throttles()

    def get_queryset(self):
        qs = ChatMessage.objects.filter(
            group=self.request.user.student.group
        ).select_related("sender")
        if self.action == "list":
            last_ids = list(
                qs.order_by("-created_at").values_list("id", flat=True)[:CHAT_HISTORY_LIMIT]
            )
            qs = qs.filter(id__in=last_ids)
        return qs

    def perform_create(self, serializer):
        serializer.save(
            sender=self.request.user,
            group=self.request.user.student.group,
        )


# ----------------------------------------------------------
# 1.9 MAQSADLAR API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Maqsadlar"],
        summary="Maqsadlar ro'yxati [Rol: Talaba]",
        description=(
            "Rol: Talaba. Talabaning o'ziga tegishli barcha shaxsiy maqsadlarini "
            "qaytaradi."
        ),
    ),
    retrieve=extend_schema(
        tags=["Maqsadlar"],
        summary="Bitta maqsad haqida ma'lumot [Rol: Talaba]",
        description=(
            "Rol: Talaba. Tanlangan maqsadning batafsil ma'lumotlarini "
            "qaytaradi."
        ),
    ),
    create=extend_schema(
        tags=["Maqsadlar"],
        summary="Yangi maqsad yaratish [Rol: Talaba]",
        description="Rol: Talaba. Talaba uchun yangi shaxsiy maqsad qo'shadi.",
    ),
    update=extend_schema(
        tags=["Maqsadlar"],
        summary="Maqsadni to'liq yangilash [Rol: Talaba]",
        description="Rol: Talaba. Tanlangan maqsad ma'lumotlarini to'liq yangilaydi.",
    ),
    partial_update=extend_schema(
        tags=["Maqsadlar"],
        summary="Maqsadni qisman yangilash [Rol: Talaba]",
        description="Rol: Talaba. Tanlangan maqsadning ayrim maydonlarini o'zgartiradi.",
    ),
    destroy=extend_schema(
        tags=["Maqsadlar"],
        summary="Maqsadni o'chirish [Rol: Talaba]",
        description="Rol: Talaba. Tanlangan maqsadni o'chiradi.",
    ),
)
class GoalViewSet(viewsets.ModelViewSet):
    serializer_class = GoalSerializer
    permission_classes = [HasStudentProfile]

    def get_queryset(self):
        return Goal.objects.filter(student=self.request.user.student)

    def perform_create(self, serializer):
        serializer.save(student=self.request.user.student)


# ----------------------------------------------------------
# 1.10 QIDIRUV API | Rol: Talaba
# ----------------------------------------------------------
@extend_schema(
    tags=["Qidiruv"],
    summary="Platformadan ma'lumot qidirish [Rol: Talaba]",
    description=(
        "Rol: Talaba. Majburiy ?q=<so'z> parametri (2-100 belgi) orqali talaba "
        "guruhiga tegishli fanlar, topshiriqlar (maksimum 10 ta) va kutubxonadagi "
        "kitoblar (maksimum 10 ta) orasidan qidiruv natijalarini qaytaradi."
    ),
    responses={200: serializers.DictField()},
)
class SearchView(APIView):
    permission_classes = [HasStudentProfile]

    def get(self, request):
        q = request.query_params.get("q", "").strip()
        if not q:
            return Response(
                {"detail": "Qidiruv so'zi (q) yuborilmagan."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 2 <= len(q) <= 100:
            return Response(
                {"detail": "Qidiruv so'zi 2 dan 100 gacha belgidan iborat bo'lishi kerak."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        student = request.user.student
        subjects = Subject.objects.filter(
            groups=student.group, name__icontains=q
        ).select_related("teacher__user")

        return Response({
            "subjects": [
                {"id": s.id, "name": s.name, "teacher": str(s.teacher) if s.teacher else None}
                for s in subjects
            ],
            "assignments": AssignmentSerializer(
                Assignment.objects.filter(
                    group=student.group, title__icontains=q
                ).select_related("subject")[:10],
                many=True,
                context={"request": request, "submitted_ids": submitted_ids_for(student)},
            ).data,
            "books": BookSerializer(
                Book.objects.filter(title__icontains=q)[:10],
                many=True,
                context={"request": request},
            ).data,
        })


# ==============================================================================
# 2-BO'LIM: TIZIMGA KIRGAN FOYDALANUVCHI API'LARI (Rol: IsAuthenticated)
# ==============================================================================

# ----------------------------------------------------------
# 2.1 E'LONLAR API | Rol: Tizimga kirgan foydalanuvchi
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["E'lonlar"],
        summary="E'lonlar ro'yxati [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Talaba uchun umumiy va o'z "
            "guruhiga tegishli e'lonlarni qaytaradi."
        ),
    ),
)
class AnnouncementViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AnnouncementSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return visible_announcements(self.request.user)


# ----------------------------------------------------------
# 2.2 BILDIRISHNOMALAR API | Rol: Tizimga kirgan foydalanuvchi
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Bildirishnomalar"],
        summary="Bildirishnomalar ro'yxati [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Tizimga kirgan "
            "foydalanuvchining o'z bildirishnomalarini qaytaradi."
        ),
    ),
    retrieve=extend_schema(
        tags=["Bildirishnomalar"],
        summary="Bitta bildirishnoma [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Tanlangan bitta "
            "bildirishnomaning batafsil ma'lumotlarini qaytaradi."
        ),
    ),
    partial_update=extend_schema(
        tags=["Bildirishnomalar"],
        summary="Bildirishnomani yangilash [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Tanlangan bildirishnoma "
            "ma'lumotlarini (masalan, o'qilganlik holatini) qisman yangilaydi."
        ),
    ),
    destroy=extend_schema(
        tags=["Bildirishnomalar"],
        summary="Bildirishnomani o'chirish [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Tanlangan bildirishnomani "
            "o'chiradi."
        ),
    ),
)
class NotificationViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ["get", "patch", "post", "delete", "head", "options"]

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)

    @extend_schema(
        tags=["Bildirishnomalar"],
        summary="Barcha bildirishnomalarni o'qilgan deb belgilash [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Foydalanuvchining barcha "
            "bildirishnomalarini o'qilgan (is_read=True) qiladi."
        ),
        request=None,
        responses={200: serializers.DictField()},
    )
    @action(detail=False, methods=["post"], url_path="read-all")
    def read_all(self, request):
        self.get_queryset().filter(is_read=False).update(is_read=True)
        return Response({"detail": "OK"})

    @extend_schema(
        tags=["Bildirishnomalar"],
        summary="O'qilgan bildirishnomalarni o'chirish [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Foydalanuvchining barcha "
            "o'qilgan (is_read=True) bildirishnomalarini o'chirib tashlaydi."
        ),
        responses={200: serializers.DictField()},
    )
    @action(detail=False, methods=["delete"], url_path="clear-read")
    def clear_read(self, request):
        deleted_count, _ = self.get_queryset().filter(is_read=True).delete()
        return Response({"deleted": deleted_count})

    @extend_schema(
        tags=["Bildirishnomalar"],
        summary="O'qilmagan bildirishnomalar soni [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Foydalanuvchining hali "
            "o'qilmagan (is_read=False) bildirishnomalari sonini qaytaradi."
        ),
        responses={200: serializers.DictField()},
    )
    @action(detail=False, url_path="unread-count")
    def unread_count(self, request):
     n = Notification.objects.filter(user=request.user, is_read=False).count()
     return Response({"unread": n})

# ----------------------------------------------------------
# 2.3 KUTUBXONA API | Rol: Tizimga kirgan foydalanuvchi
# ----------------------------------------------------------
@extend_schema_view(
    list=extend_schema(
        tags=["Kutubxona"],
        summary="Kitoblar ro'yxati [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Kutubxonadagi kitoblar "
            "ro'yxatini qaytaradi. Ixtiyoriy ?q=<matn> parametri orqali kitob "
            "nomi yoki muallifi bo'yicha qidirish mumkin."
        ),
    ),
)
class BookViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = BookSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        q = self.request.query_params.get("q", "").strip()
        if not q:
            return Book.objects.all()
        return Book.objects.filter(Q(title__icontains=q) | Q(author__icontains=q))


# ----------------------------------------------------------
# 2.4 SOZLAMALAR API | Rol: Tizimga kirgan foydalanuvchi
# ----------------------------------------------------------
@extend_schema_view(
    get=extend_schema(
        tags=["Sozlamalar"],
        summary="Foydalanuvchi sozlamalarini olish [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Foydalanuvchining til, "
            "qorong'i rejim va bildirishnomalarga oid sozlamalarini qaytaradi."
        ),
        responses={200: UserSettingsSerializer},
    ),
    patch=extend_schema(
        tags=["Sozlamalar"],
        summary="Sozlamalarni yangilash [Rol: Tizimga kirgan foydalanuvchi]",
        description=(
            "Rol: Tizimga kirgan foydalanuvchi. Foydalanuvchiga til, "
            "qorong'i rejim va bildirishnoma sozlamalarini qisman o'zgartirish "
            "imkonini beradi."
        ),
        request=UserSettingsSerializer,
        responses={200: UserSettingsSerializer},
    ),
)
class SettingsView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        obj, _ = UserSettings.objects.get_or_create(user=request.user)
        return Response(UserSettingsSerializer(obj).data)

    def patch(self, request):
        obj, _ = UserSettings.objects.get_or_create(user=request.user)
        s = UserSettingsSerializer(obj, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(s.data)


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_old_password(self, value):
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Joriy parol noto'g'ri.")
        return value

    def validate(self, attrs):
        if attrs["old_password"] == attrs["new_password"]:
            raise serializers.ValidationError(
                {"new_password": "Yangi parol eskisidan farq qilishi kerak."}
            )
        validate_password(attrs["new_password"], self.context["request"].user)
        return attrs


@extend_schema(
    tags=["Sozlamalar"],
    summary="Parolni o'zgartirish [Rol: Tizimga kirgan foydalanuvchi]",
    description=(
        "Rol: Tizimga kirgan foydalanuvchi. Joriy parolni (old_password) "
        "tekshirib, foydalanuvchi parolini yangi parolga (new_password) "
        "o'zgartiradi."
    ),
    request=ChangePasswordSerializer,
    responses={200: serializers.DictField()},
)
class ChangePasswordView(APIView):
    """POST /api/settings/change-password/ {old_password, new_password}"""

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [PasswordChangeThrottle]

    def post(self, request):
        s = ChangePasswordSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        request.user.set_password(s.validated_data["new_password"])
        request.user.save(update_fields=["password"])
        return Response(
            {"detail": "Parol muvaffaqiyatli o'zgartirildi. Qayta kiring."},
            status=status.HTTP_200_OK,
        )





def _parse_att_date(raw_date):
    if isinstance(raw_date, date):
        return raw_date
    if isinstance(raw_date, str):
        try:
            return date.fromisoformat(raw_date.strip())
        except ValueError:
            pass
    raise ValidationError({"date": ["Sana YYYY-MM-DD formatida bo'lishi kerak."]})


def _serialize_admin_user(u):
    roles = []
    if u.is_staff or u.is_superuser:
        roles.append("admin")
    if hasattr(u, "teacher") and u.teacher is not None:
        roles.append("teacher")
    if hasattr(u, "student") and u.student is not None:
        roles.append("student")
    return {
        "id": u.id,
        "username": u.username,
        "first_name": u.first_name,
        "last_name": u.last_name,
        "is_active": u.is_active,
        "role": roles[0] if roles else None,
        "roles": roles,
    }


def _paginated_response(request, items, limit=20):
    total = len(items)
    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    start = (page - 1) * limit
    end = start + limit
    sliced = items[start:end]

    base_uri = request.build_absolute_uri(request.path)
    next_url = f"{base_uri}?page={page + 1}" if end < total else None
    prev_url = f"{base_uri}?page={page - 1}" if page > 1 else None

    return Response(
        {
            "count": total,
            "next": next_url,
            "previous": prev_url,
            "results": sliced,
        },
        status=status.HTTP_200_OK,
    )


class HasTeacherProfile(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and hasattr(request.user, "teacher")
            and request.user.teacher is not None
        )


class IsAdminRole(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and (request.user.is_staff or request.user.is_superuser)
        )


def parse_positive_int(raw_val, field_name="id"):
    try:
        val = int(raw_val)
    except (TypeError, ValueError):
        raise ValidationError({field_name: ["Musbat butun son bo'lishi kerak."]})
    if val <= 0:
        raise ValidationError({field_name: ["Musbat butun son bo'lishi kerak."]})
    return val


def _parse_att_date(raw_date):
    if isinstance(raw_date, date):
        return raw_date
    if isinstance(raw_date, str):
        try:
            return date.fromisoformat(raw_date.strip())
        except ValueError:
            pass
    raise ValidationError({"date": ["Sana YYYY-MM-DD formatida bo'lishi kerak."]})


def _serialize_admin_user(u):
    roles = []
    if u.is_staff or u.is_superuser:
        roles.append("admin")
    if hasattr(u, "teacher") and u.teacher is not None:
        roles.append("teacher")
    if hasattr(u, "student") and u.student is not None:
        roles.append("student")
    return {
        "id": u.id,
        "username": u.username,
        "first_name": u.first_name,
        "last_name": u.last_name,
        "is_active": u.is_active,
        "role": roles[0] if roles else None,
        "roles": roles,
    }


def _serialize_admin_group(group):
    return {
        "id": group.id,
        "name": group.name,
        "direction": group.direction,
    }


def _paginated_response(request, items, limit=20):
    total = len(items)
    try:
        page = max(1, int(request.query_params.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    start = (page - 1) * limit
    end = start + limit
    sliced = items[start:end]

    base_uri = request.build_absolute_uri(request.path)
    next_url = f"{base_uri}?page={page + 1}" if end < total else None
    prev_url = f"{base_uri}?page={page - 1}" if page > 1 else None

    return Response(
        {
            "count": total,
            "next": next_url,
            "previous": prev_url,
            "results": sliced,
        },
        status=status.HTTP_200_OK,
    )


# ==================== O'QITUVCHI ====================


class TeacherAttendanceView(APIView):
    """
    GET  /api/teacher/attendance/?group=<id>&subject=<id>&date=YYYY-MM-DD
    POST /api/teacher/attendance/ -> {"subject": 1, "date": "2026-12-10", "records": [{"student": 1, "status": "present"}]}
    """

    permission_classes = [HasTeacherProfile]

    def _get_teacher_subject(self, user, subject_id):
        return get_object_or_404(
            Subject.objects.prefetch_related("groups"),
            id=subject_id,
            teacher=user.teacher,
        )

    @extend_schema(
        tags=["O'qituvchi"],
        summary="Davomat ro'yxatini ko'rish",
        responses={200: serializers.DictField()},
    )
    def get(self, request):
        subject_id = (
            parse_positive_int(request.query_params.get("subject"), "subject")
            if request.query_params.get("subject")
            else None
        )
        qs = Attendance.objects.filter(
            subject__teacher=request.user.teacher
        ).select_related("student__user", "subject")

        if subject_id:
            qs = qs.filter(subject_id=subject_id)
        if request.query_params.get("group"):
            group_id = parse_positive_int(request.query_params.get("group"), "group")
            qs = qs.filter(student__group_id=group_id)
        if request.query_params.get("date"):
            parsed_date = _parse_att_date(request.query_params.get("date"))
            qs = qs.filter(date=parsed_date)

        data = [
            {
                "id": item.id,
                "student": item.student_id,
                "student_name": item.student.user.get_full_name()
                or item.student.user.username,
                "subject": item.subject_id,
                "subject_name": item.subject.name,
                "date": item.date.isoformat(),
                "status": item.status,
            }
            for item in qs
        ]
        return Response({"results": data}, status=status.HTTP_200_OK)

    @extend_schema(
        tags=["O'qituvchi"],
        summary="Davomat belgilash",
        request=serializers.DictField(),
        responses={200: serializers.DictField()},
    )
    def post(self, request):
        subject_id = parse_positive_int(request.data.get("subject"), "subject")
        parsed_date = _parse_att_date(request.data.get("date"))
        records = request.data.get("records")

        if not isinstance(records, list) or not records:
            raise ValidationError(
                {"detail": "date va records (bo'sh bo'lmagan ro'yxat) majburiy."}
            )

        subject = self._get_teacher_subject(request.user, subject_id)
        allowed_group_ids = set(subject.groups.values_list("id", flat=True))
        saved = []

        with transaction.atomic():
            for row in records:
                student_id = parse_positive_int(row.get("student"), "student")
                att_status = row.get("status")
                if att_status not in ATTENDANCE_STATUSES:
                    raise ValidationError(
                        {
                            "status": f"Holat quyidagilardan biri bo'lishi kerak: {', '.join(sorted(ATTENDANCE_STATUSES))}."
                        }
                    )

                student = get_object_or_404(
                    Student.objects.select_related("user"), id=student_id
                )
                if student.group_id not in allowed_group_ids:
                    raise ValidationError(
                        {
                            "student": f"Talaba (id={student.id}) ushbu fanga biriktirilgan guruhda emas."
                        }
                    )

                obj, _ = Attendance.objects.update_or_create(
                    student=student,
                    subject=subject,
                    date=parsed_date,
                    defaults={"status": att_status},
                )
                saved.append(
                    {
                        "id": obj.id,
                        "student": obj.student_id,
                        "subject": obj.subject_id,
                        "date": obj.date.isoformat(),
                        "status": obj.status,
                    }
                )

        return Response({"results": saved, "count": len(saved)}, status=status.HTTP_200_OK)


class SubmissionGradeView(APIView):
    """PATCH /api/submissions/<id>/grade/ -> {"score": 5, "teacher_comment": "Yaxshi"}"""

    permission_classes = [HasTeacherProfile]

    @extend_schema(
        tags=["O'qituvchi"],
        summary="Topshiriqqa baho qo'yish",
        request=serializers.DictField(),
        responses={200: serializers.DictField()},
    )
    def patch(self, request, pk):
        submission = get_object_or_404(
            Submission.objects.select_related("assignment__subject"),
            id=pk,
            assignment__subject__teacher=request.user.teacher,
        )

        if "score" not in request.data:
            raise ValidationError({"score": ["Baho (score) majburiy."]})

        score = parse_positive_int(request.data.get("score"), "score")
        if not (1 <= score <= 5):
            raise ValidationError({"score": ["Baho 1 dan 5 gacha bo'lishi kerak."]})

        comment = request.data.get("teacher_comment", submission.teacher_comment)
        submission.score = score
        submission.teacher_comment = str(comment).strip()
        submission.save(update_fields=["score", "teacher_comment"])

        return Response(
            {
                "id": submission.id,
                "assignment": submission.assignment_id,
                "student": submission.student_id,
                "score": submission.score,
                "teacher_comment": submission.teacher_comment,
                "is_late": submission.is_late,
            },
            status=status.HTTP_200_OK,
        )


class TeacherClassesView(APIView):
    """GET /api/teacher/classes/"""

    permission_classes = [HasTeacherProfile]

    @extend_schema(
        tags=["O'qituvchi"],
        summary="O'qituvchi fanlari va guruhlari",
        responses={200: serializers.DictField()},
    )
    def get(self, request):
        subjects = (
            Subject.objects.filter(teacher=request.user.teacher)
            .prefetch_related("groups")
            .order_by("id")
        )
        items = []
        for subj in subjects:
            for grp in subj.groups.all().order_by("id"):
                items.append(
                    {
                        "id": f"{subj.id}-{grp.id}",
                        "subject_id": subj.id,
                        "subject_name": subj.name,
                        "group_id": grp.id,
                        "group_name": grp.name,
                        "direction": grp.direction,
                    }
                )
        return _paginated_response(request, items)


class TeacherStudentsView(APIView):
    """GET /api/teacher/students/?group=<id>&search=..."""

    permission_classes = [HasTeacherProfile]

    @extend_schema(
        tags=["O'qituvchi"],
        summary="O'qituvchi guruhlaridagi talabalar",
        responses={200: serializers.DictField()},
    )
    def get(self, request):
        group_ids = set(
            Subject.objects.filter(teacher=request.user.teacher).values_list(
                "groups__id", flat=True
            )
        )
        group_ids.discard(None)

        qs = (
            Student.objects.filter(group_id__in=group_ids)
            .select_related("user", "group")
            .order_by("id")
        )

        if request.query_params.get("group"):
            group_id = parse_positive_int(request.query_params.get("group"), "group")
            qs = qs.filter(group_id=group_id)

        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(student_id__icontains=search)
                | Q(user__username__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
            )

        data = [
            {
                "id": st.id,
                "student_id": st.student_id,
                "full_name": st.user.get_full_name() or st.user.username,
                "username": st.user.username,
                "group": st.group_id,
                "group_name": st.group.name,
                "course": st.course,
            }
            for st in qs
        ]
        return _paginated_response(request, data)


class TeacherAssignmentSubmissionsView(APIView):
    """GET /api/teacher/assignments/<int:pk>/submissions/"""

    permission_classes = [HasTeacherProfile]

    @extend_schema(
        tags=["O'qituvchi"],
        summary="Topshiriqqa yuborilgan javoblar ro'yxati",
        responses={200: serializers.DictField()},
    )
    def get(self, request, pk):
        assignment = get_object_or_404(
            Assignment.objects.select_related("subject", "group"),
            id=pk,
            subject__teacher=request.user.teacher,
        )
        submissions = (
            Submission.objects.filter(assignment=assignment)
            .select_related("student__user", "student__group")
            .order_by("-submitted_at")
        )
        data = [
            {
                "id": sub.id,
                "assignment": sub.assignment_id,
                "student": sub.student_id,
                "student_name": sub.student.user.get_full_name()
                or sub.student.user.username,
                "group_name": sub.student.group.name,
                "comment": sub.comment,
                "file_url": sub.file.url if sub.file else None,
                "submitted_at": sub.submitted_at.isoformat(),
                "is_late": sub.is_late,
                "score": sub.score,
                "teacher_comment": sub.teacher_comment,
            }
            for sub in submissions
        ]
        return _paginated_response(request, data)


# ==================== ADMIN ====================


class AdminUserListCreateView(APIView):
    """
    GET  /api/admin/users/?role=student|teacher|admin&search=...&page=1
    POST /api/admin/users/
    """

    permission_classes = [IsAdminRole]

    @extend_schema(
        tags=["Admin"],
        summary="Foydalanuvchilar ro'yxati",
        responses={200: serializers.DictField()},
    )
    def get(self, request):
        qs = User.objects.select_related("student", "teacher").order_by("id")
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(username__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )

        role = (request.query_params.get("role") or "").strip().lower()
        users = [_serialize_admin_user(u) for u in qs]
        if role:
            users = [u for u in users if role in u["roles"]]

        return _paginated_response(request, users)

    @extend_schema(
        tags=["Admin"],
        summary="Yangi foydalanuvchi yaratish",
        request=serializers.DictField(),
        responses={201: serializers.DictField()},
    )
    def post(self, request):
        username = (request.data.get("username") or "").strip()
        password = request.data.get("password") or ""
        first_name = (request.data.get("first_name") or "").strip()
        last_name = (request.data.get("last_name") or "").strip()
        role = (request.data.get("role") or "student").strip().lower()

        if not username or not password:
            raise ValidationError({"detail": "username va password majburiy."})
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({"username": ["Bu login allaqachon band."]})
        if role not in {"student", "teacher", "admin"}:
            raise ValidationError(
                {"role": ["Rol student, teacher yoki admin bo'lishi kerak."]}
            )

        with transaction.atomic():
            user = User.objects.create_user(
                username=username,
                password=password,
                first_name=first_name,
                last_name=last_name,
                is_staff=(role == "admin"),
            )
            if role == "teacher":
                Teacher.objects.get_or_create(user=user)
            elif role == "student":
                group_id = request.data.get("group")
                student_id = (
                    request.data.get("student_id") or f"STU{user.id:05d}"
                ).strip()
                group = (
                    get_object_or_404(Group, id=parse_positive_int(group_id, "group"))
                    if group_id
                    else Group.objects.first()
                )
                if group is None:
                    raise ValidationError({"group": ["Talaba uchun guruh mavjud emas."]})
                Student.objects.create(user=user, group=group, student_id=student_id)

        user.refresh_from_db()
        return Response(_serialize_admin_user(user), status=status.HTTP_201_CREATED)


class AdminUserDetailView(APIView):
    """GET / PATCH / DELETE /api/admin/users/<int:pk>/"""

    permission_classes = [IsAdminRole]

    @extend_schema(
        tags=["Admin"],
        summary="Foydalanuvchi ma'lumotini ko'rish",
        operation_id="admin_users_retrieve",
        responses={200: serializers.DictField()},
    )
    def get(self, request, pk):
        user = get_object_or_404(
            User.objects.select_related("student", "teacher"), id=pk
        )
        return Response(_serialize_admin_user(user), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin"],
        summary="Foydalanuvchini tahrirlash",
        operation_id="admin_users_partial_update",
        request=serializers.DictField(),
        responses={200: serializers.DictField()},
    )
    def patch(self, request, pk):
        user = get_object_or_404(
            User.objects.select_related("student", "teacher"), id=pk
        )
        changed = []
        for field in ("first_name", "last_name"):
            if field in request.data:
                setattr(user, field, str(request.data[field]).strip()[:150])
                changed.append(field)
        if "is_active" in request.data:
            user.is_active = bool(request.data["is_active"])
            changed.append("is_active")
        if changed:
            user.save(update_fields=changed)

        return Response(_serialize_admin_user(user), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin"],
        summary="Foydalanuvchini o'chirish",
        operation_id="admin_users_destroy",
        responses={204: None},
    )
    def delete(self, request, pk):
        user = get_object_or_404(User, id=pk)
        user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminGroupListCreateView(APIView):
    """GET / POST /api/admin/groups/"""

    permission_classes = [IsAdminRole]

    @extend_schema(
        tags=["Admin"],
        summary="Guruhlar ro'yxati",
        responses={200: serializers.DictField()},
    )
    def get(self, request):
        groups = Group.objects.order_by("id")
        data = [_serialize_admin_group(g) for g in groups]
        return _paginated_response(request, data)

    @extend_schema(
        tags=["Admin"],
        summary="Yangi guruh yaratish",
        request=serializers.DictField(),
        responses={201: serializers.DictField()},
    )
    def post(self, request):
        raw_name = request.data.get("name")
        name = str(raw_name).strip() if raw_name is not None else ""
        if not name:
            raise ValidationError({"name": ["Guruh nomi majburiy."]})
        if Group.objects.filter(name__iexact=name).exists():
            raise ValidationError({"name": ["Bunday guruh allaqachon mavjud."]})

        raw_direction = request.data.get("direction")
        direction = (
            str(raw_direction).strip()
            if raw_direction is not None and str(raw_direction).strip()
            else "Umumiy yo'nalish"
        )

        group = Group.objects.create(name=name[:20], direction=direction[:100])
        return Response(_serialize_admin_group(group), status=status.HTTP_201_CREATED)


class AdminGroupDetailView(APIView):
    """GET / PATCH / DELETE /api/admin/groups/<int:pk>/"""

    permission_classes = [IsAdminRole]

    @extend_schema(
        tags=["Admin"],
        summary="Guruh ma'lumotini ko'rish",
        operation_id="admin_groups_retrieve",
        responses={200: serializers.DictField()},
    )
    def get(self, request, pk):
        group = get_object_or_404(Group, id=pk)
        return Response(_serialize_admin_group(group), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin"],
        summary="Guruhni tahrirlash",
        operation_id="admin_groups_partial_update",
        request=serializers.DictField(),
        responses={200: serializers.DictField()},
    )
    def patch(self, request, pk):
        group = get_object_or_404(Group, id=pk)
        changed = []

        if "name" in request.data:
            raw_name = request.data["name"]
            if raw_name is None:
                raise ValidationError({"name": ["Guruh nomi bo'sh bo'lmasligi kerak."]})
            name = str(raw_name).strip()
            if not name:
                raise ValidationError({"name": ["Guruh nomi bo'sh bo'lmasligi kerak."]})
            if Group.objects.filter(name__iexact=name).exclude(pk=group.pk).exists():
                raise ValidationError({"name": ["Bunday guruh allaqachon mavjud."]})
            group.name = name[:20]
            changed.append("name")

        if "direction" in request.data:
            raw_direction = request.data["direction"]
            if raw_direction is None:
                raise ValidationError({"direction": ["Yo'nalish bo'sh bo'lmasligi kerak."]})
            direction = str(raw_direction).strip()
            if not direction:
                raise ValidationError({"direction": ["Yo'nalish bo'sh bo'lmasligi kerak."]})
            group.direction = direction[:100]
            changed.append("direction")

        if changed:
            group.save(update_fields=changed)

        return Response(_serialize_admin_group(group), status=status.HTTP_200_OK)

    @extend_schema(
        tags=["Admin"],
        summary="Guruhni o'chirish",
        operation_id="admin_groups_destroy",
        responses={204: None},
    )
    def delete(self, request, pk):
        group = get_object_or_404(Group, id=pk)
        try:
            group.delete()
        except ProtectedError:
            raise ValidationError(
                {
                    "detail": [
                        "Bu guruhga biriktirilgan talabalar bor, avval ularni boshqa guruhga o'tkazing."
                    ]
                }
            )
        return Response(status=status.HTTP_204_NO_CONTENT)