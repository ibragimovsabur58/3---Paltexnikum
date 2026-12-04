from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

User = settings.AUTH_USER_MODEL


class Group(models.Model):
    name = models.CharField(max_length=20, unique=True)  # T-23-01
    direction = models.CharField(max_length=100)  # Dasturiy ta'minot

    def __str__(self):
        return self.name


class Teacher(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="teacher")
    phone = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class Student(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="student")
    student_id = models.CharField(max_length=20, unique=True)  # 20231045
    group = models.ForeignKey(Group, on_delete=models.PROTECT, related_name="students")
    course = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(6)]
    )
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    phone = models.CharField(max_length=20, blank=True)
    birth_date = models.DateField(blank=True, null=True)
    address = models.CharField(max_length=255, blank=True)
    bio = models.TextField(blank=True)

    def __str__(self):
        name = self.user.get_full_name() or self.user.get_username()
        return f"{name} ({self.student_id})"


class Subject(models.Model):
    name = models.CharField(max_length=100)
    teacher = models.ForeignKey(
        Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name="subjects"
    )
    groups = models.ManyToManyField(Group, related_name="subjects")

    def __str__(self):
        return self.name


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = "present", "Keldi"
        ABSENT = "absent", "Qoldirilgan"
        LATE = "late", "Kechikish"

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="attendances")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="attendances")
    date = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(
                fields=["student", "subject", "date"],
                name="uniq_attendance_student_subject_date",
            )
        ]

    def __str__(self):
        return f"{self.student} - {self.subject} - {self.date} ({self.status})"


class Grade(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="grades")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="grades")
    score = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )  # 1..5
    date = models.DateField(default=timezone.localdate)
    given_by = models.ForeignKey(
        Teacher, on_delete=models.SET_NULL, null=True, blank=True, related_name="given_grades"
    )

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.student} - {self.subject}: {self.score}"

    def clean(self):
        if self.student_id and self.subject_id:
            if not self.subject.groups.filter(pk=self.student.group_id).exists():
                raise ValidationError("Bu fan talabaning guruhiga biriktirilmagan.")


class Assignment(models.Model):
    class Kind(models.TextChoices):
        CONTROL = "control", "Nazorat ishi"
        PRACTICE = "practice", "Amaliy ish"
        TEST = "test", "Test"
        BSB = "bsb", "BSB"

    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="assignments")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="assignments")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    due_date = models.DateField()

    class Meta:
        ordering = ["due_date"]

    def __str__(self):
        return self.title

    def clean(self):
        if self.subject_id and self.group_id:
            if not self.subject.groups.filter(pk=self.group_id).exists():
                raise ValidationError("Bu fan tanlangan guruhga biriktirilmagan.")


class Submission(models.Model):
    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="submissions")
    file = models.FileField(
        upload_to="submissions/",
        blank=True,
        validators=[FileExtensionValidator(["pdf", "doc", "docx", "zip", "png", "jpg", "jpeg", "txt"])],
    )
    comment = models.TextField(blank=True)
    submitted_at = models.DateTimeField(default=timezone.now)
    score = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    teacher_comment = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "student"], name="uniq_submission_assignment_student"
            )
        ]

    def __str__(self):
        return f"{self.student} -> {self.assignment}"

    @property
    def is_late(self):
        return timezone.localtime(self.submitted_at).date() > self.assignment.due_date

    def clean(self):
        if self.assignment_id and self.student_id:
            if self.assignment.group_id != self.student.group_id:
                raise ValidationError("Bu vazifa talabaning guruhiga tegishli emas.")


class Lesson(models.Model):  # Dars jadvali
    class Weekday(models.IntegerChoices):
        MON = 1, "Dushanba"
        TUE = 2, "Seshanba"
        WED = 3, "Chorshanba"
        THU = 4, "Payshanba"
        FRI = 5, "Juma"
        SAT = 6, "Shanba"
        SUN = 7, "Yakshanba"

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="lessons")
    subject = models.ForeignKey(Subject, on_delete=models.CASCADE, related_name="lessons")
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["weekday", "start_time"]

    def __str__(self):
        return f"{self.group} - {self.subject} ({self.get_weekday_display()} {self.start_time:%H:%M})"

    def clean(self):
        if self.start_time and self.end_time and self.start_time >= self.end_time:
            raise ValidationError("Boshlanish vaqti tugash vaqtidan oldin bo'lishi kerak.")


class Announcement(models.Model):  # Eslatmalar
    title = models.CharField(max_length=200)
    text = models.TextField(blank=True)
    group = models.ForeignKey(
        Group, on_delete=models.CASCADE, null=True, blank=True, related_name="announcements",
        help_text="Bo'sh qoldirilsa, hamma ko'radi",
    )
    author = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class Notification(models.Model):  # Bildirishnomalar
    class Category(models.TextChoices):
        INFO = "info", "Umumiy"
        GRADE = "grade", "Baho"
        ASSIGNMENT = "assignment", "Vazifa"
        ATTENDANCE = "attendance", "Davomat"
        SYSTEM = "system", "Tizim"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.INFO)
    title = models.CharField(max_length=200)
    text = models.TextField(blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read"])]

    def __str__(self):
        return self.title


class Book(models.Model):  # Kutubxona
    title = models.CharField(max_length=200)
    author = models.CharField(max_length=150, blank=True)
    file = models.FileField(
        upload_to="books/",
        validators=[FileExtensionValidator(["pdf", "epub", "doc", "docx"])],
    )

    def __str__(self):
        return self.title


class ChatMessage(models.Model):  # Guruh chat
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.CASCADE)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["group", "created_at"])]

    def __str__(self):
        return f"{self.sender} ({self.group}): {self.text[:30]}"


class Goal(models.Model):  # Maqsadlar
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="goals")
    title = models.CharField(max_length=200)
    is_done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_done", "-created_at"]

    def __str__(self):
        return self.title


class UserSettings(models.Model):  # Sozlamalar
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="hub_settings")
    language = models.CharField(
        max_length=5,
        default="uz",
        choices=[("uz", "O'zbekcha"), ("ru", "Русский"), ("en", "English")],
    )
    dark_mode = models.BooleanField(default=True)
    notifications_enabled = models.BooleanField(default=True)
    email_notifications = models.BooleanField(default=False)
    deadline_reminders = models.BooleanField(default=True)
    grade_notifications = models.BooleanField(default=True)

    def __str__(self):
        return f"Sozlamalar: {self.user}"


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_settings(sender, instance, created, **kwargs):
    """Yangi foydalanuvchi yaratilganda sozlamalari avtomatik yaratiladi."""
    if created:
        UserSettings.objects.get_or_create(user=instance)