from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import (
    Announcement, Assignment, Attendance, Book, ChatMessage, Goal, Grade,
    Lesson, Notification, Student, Submission, UserSettings,
)

MAX_AVATAR_SIZE = 2 * 1024 * 1024  # 2 MB
MAX_SUBMISSION_SIZE = 10 * 1024 * 1024  # 10 MB


def _full_name(user):
    return user.get_full_name() or user.get_username()


class StudentSerializer(serializers.ModelSerializer):
    """Ro'yxatlarda select_related("user", "group") ishlating."""
    full_name = serializers.SerializerMethodField()
    group = serializers.CharField(source="group.name", read_only=True)
    direction = serializers.CharField(source="group.direction", read_only=True)

    class Meta:
        model = Student
        fields = ["id", "full_name", "student_id", "group", "direction", "course", "avatar"]
        read_only_fields = ["student_id", "course"]

    def get_full_name(self, obj):
        return _full_name(obj.user)


class ProfileUpdateSerializer(serializers.Serializer):
    """Profilni tahrirlash"""
    first_name = serializers.CharField(required=False, max_length=150)
    last_name = serializers.CharField(required=False, max_length=150)
    avatar = serializers.ImageField(required=False)

    def validate_avatar(self, value):
        if value.size > MAX_AVATAR_SIZE:
            raise serializers.ValidationError("Rasm hajmi 2 MB dan oshmasligi kerak.")
        return value

    def update(self, student, data):
        user = student.user
        with transaction.atomic():
            changed = []
            for field in ("first_name", "last_name"):
                if field in data:
                    setattr(user, field, data[field])
                    changed.append(field)
            if changed:
                user.save(update_fields=changed)
            if "avatar" in data:
                student.avatar = data["avatar"]
                student.save(update_fields=["avatar"])
        return student

    def to_representation(self, instance):
        # Javobda to'liq talaba ma'lumotini qaytaradi (Student da first_name yo'q)
        return StudentSerializer(instance, context=self.context).data


class AttendanceSerializer(serializers.ModelSerializer):
    subject = serializers.CharField(source="subject.name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Attendance
        fields = ["id", "subject", "date", "status", "status_display"]


class GradeSerializer(serializers.ModelSerializer):
    subject = serializers.CharField(source="subject.name", read_only=True)

    class Meta:
        model = Grade
        fields = ["id", "subject", "score", "date"]


class AssignmentSerializer(serializers.ModelSerializer):
    """
    View'da N+1 ni oldini olish uchun context ga topshirilgan vazifalar ID larini bering:
        ids = set(Submission.objects.filter(student=student).values_list("assignment_id", flat=True))
        AssignmentSerializer(qs, many=True, context={"request": request, "submitted_ids": ids})
    queryset: Assignment.objects.select_related("subject")
    """
    subject = serializers.CharField(source="subject.name", read_only=True)
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    days_left = serializers.SerializerMethodField()
    submitted = serializers.SerializerMethodField()

    class Meta:
        model = Assignment
        fields = ["id", "title", "subject", "kind", "kind_display", "due_date", "days_left", "submitted"]

    def get_days_left(self, obj):
        return (obj.due_date - timezone.localdate()).days

    def get_submitted(self, obj):
        ids = self.context.get("submitted_ids")
        if ids is not None:
            return obj.id in ids
        student = getattr(self.context["request"].user, "student", None)
        return bool(student) and obj.submissions.filter(student=student).exists()


class SubmissionSerializer(serializers.ModelSerializer):
    """assignment va student view'da perform_create(serializer.save(assignment=..., student=...)) orqali beriladi."""

    is_late = serializers.BooleanField(read_only=True)

    class Meta:
        model = Submission
        fields = [
            "id", "assignment", "file", "comment", "submitted_at",
            "is_late", "score", "teacher_comment",
        ]
        read_only_fields = ["submitted_at", "assignment", "score", "teacher_comment"]

    def validate_file(self, value):
        if value and value.size > MAX_SUBMISSION_SIZE:
            raise serializers.ValidationError("Fayl hajmi 10 MB dan oshmasligi kerak.")
        return value

    def validate(self, attrs):
        has_file = bool(attrs.get("file")) or bool(self.instance and self.instance.file)
        has_comment = bool(attrs.get("comment", "").strip()) or bool(self.instance and self.instance.comment)
        if not has_file and not has_comment:
            raise serializers.ValidationError("Fayl yoki izoh yuborilishi kerak.")
        return attrs


class LessonSerializer(serializers.ModelSerializer):
    """queryset: Lesson.objects.select_related("subject__teacher__user")"""
    subject = serializers.CharField(source="subject.name", read_only=True)
    teacher = serializers.SerializerMethodField()
    weekday_name = serializers.CharField(source="get_weekday_display", read_only=True)

    class Meta:
        model = Lesson
        fields = ["id", "subject", "teacher", "weekday", "weekday_name", "start_time", "end_time", "room"]

    def get_teacher(self, obj):
        t = obj.subject.teacher
        return str(t) if t else None


class AnnouncementSerializer(serializers.ModelSerializer):
    author_name = serializers.SerializerMethodField()
    group_name = serializers.CharField(source="group.name", read_only=True, default=None)

    class Meta:
        model = Announcement
        fields = ["id", "title", "text", "group", "group_name", "author_name", "created_at"]
        read_only_fields = ["created_at"]

    def get_author_name(self, obj):
        return _full_name(obj.author) if obj.author else None


class NotificationSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source="get_category_display", read_only=True)

    class Meta:
        model = Notification
        fields = ["id", "category", "category_display", "title", "text", "is_read", "created_at"]
        read_only_fields = ["category", "title", "text", "created_at"]


class BookSerializer(serializers.ModelSerializer):
    """To'liq fayl URL uchun serializer'ga context={"request": request} bering."""

    class Meta:
        model = Book
        fields = ["id", "title", "author", "file"]


class ChatMessageSerializer(serializers.ModelSerializer):
    sender_name = serializers.SerializerMethodField()
    is_mine = serializers.SerializerMethodField()
    text = serializers.CharField(max_length=2000)  # bo'shliqlar avtomatik kesiladi

    class Meta:
        model = ChatMessage
        fields = ["id", "sender_name", "is_mine", "text", "created_at"]
        read_only_fields = ["created_at"]

    def get_sender_name(self, obj):
        return _full_name(obj.sender)

    def get_is_mine(self, obj):
        request = self.context.get("request")
        return bool(request) and obj.sender_id == request.user.id


class GoalSerializer(serializers.ModelSerializer):
    title = serializers.CharField(max_length=200)

    class Meta:
        model = Goal
        fields = ["id", "title", "is_done", "created_at"]
        read_only_fields = ["created_at"]


class UserSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSettings
        fields = [
            "language", "dark_mode", "notifications_enabled",
            "email_notifications", "deadline_reminders", "grade_notifications",
        ]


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