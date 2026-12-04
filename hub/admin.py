"""
Ro'yxatdan o'tish yo'q, shuning uchun talaba va o'qituvchilarni admin panel orqali yaratasiz:
1) Users -> foydalanuvchi qo'shing (login + parol)
2) Students (yoki Teachers) -> shu foydalanuvchini tanlab profil yarating
"""
from django.contrib import admin

from .models import (
    Announcement, Assignment, Attendance, Book, ChatMessage, Goal, Grade, Group,
    Lesson, Notification, Student, Subject, Submission, Teacher, UserSettings,
)


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ("name", "direction")
    search_fields = ("name", "direction")


@admin.register(Teacher)
class TeacherAdmin(admin.ModelAdmin):
    list_display = ("user", "phone")
    search_fields = ("user__username", "user__first_name", "user__last_name")
    autocomplete_fields = ("user",)


@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ("user", "student_id", "group", "course")
    list_filter = ("group", "course")
    search_fields = ("student_id", "user__username", "user__first_name", "user__last_name")
    autocomplete_fields = ("user",)


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "teacher")
    filter_horizontal = ("groups",)
    search_fields = ("name",)


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "date", "status")
    list_filter = ("status", "subject", "date")


@admin.register(Grade)
class GradeAdmin(admin.ModelAdmin):
    list_display = ("student", "subject", "score", "date", "given_by")
    list_filter = ("subject", "date")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("title", "subject", "group", "kind", "due_date")
    list_filter = ("group", "kind")


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ("student", "assignment", "submitted_at", "score")


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ("group", "subject", "weekday", "start_time", "end_time", "room")
    list_filter = ("group", "weekday")


admin.site.register(Announcement)
admin.site.register(Notification)
admin.site.register(Book)
admin.site.register(ChatMessage)
admin.site.register(Goal)
admin.site.register(UserSettings)