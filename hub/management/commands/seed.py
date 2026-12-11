"""
Test ma'lumotlar yaratadi (rasmdagi dashboardga mos).

Joylashuvi:  hub/management/commands/seed.py
             (management/ va commands/ papkalarida bo'sh __init__.py bo'lishi shart)

Ishlatish:   python manage.py seed
Talaba:      azizbek / test12345
O'qituvchi:  teacher1 / test12345   (Matematika, Karimov A.)
Admin:       admin2 / test12345
Qayta ishga tushirsa ham takrorlanmaydi (demo ma'lumotlar tozalanib, qayta yaratiladi).
"""
import random
from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from hub.models import (
    Announcement, Assignment, Attendance, Goal, Grade, Group, Lesson,
    Notification, Student, Subject, Teacher,
)

User = get_user_model()
PASSWORD = "test12345"
ADMIN_USERNAME = "admin2"

TEACHERS = [  # (fan, familiya, ism)
    ("Matematika", "Karimov", "A."),
    ("Dasturlash asoslari", "Rahimova", "N."),
    ("Ingliz tili", "Smith", "J."),
    ("Fizika", "Tursunov", "B."),
    ("Ma'lumotlar bazasi", "Qodirov", "S."),
]
DEMO_USERNAMES = (
    ["azizbek", ADMIN_USERNAME]
    + [f"demo{n}" for n in range(1, 5)]
    + [f"teacher{n}" for n in range(1, len(TEACHERS) + 1)]
)


class Command(BaseCommand):
    help = "Demo ma'lumotlarni yaratadi (Aliyev Azizbek, T-23-01)"

    @transaction.atomic
    def handle(self, *args, **options):
        random.seed(42)
        today = timezone.localdate()

        # --- Eski demo ma'lumotlarni tozalaymiz (qayta ishlatish uchun) ---
        User.objects.filter(username__in=DEMO_USERNAMES).delete()
        group, _ = Group.objects.get_or_create(
            name="T-23-01", defaults={"direction": "Dasturiy ta'minot"}
        )
        Assignment.objects.filter(group=group).delete()
        Lesson.objects.filter(group=group).delete()
        Announcement.objects.filter(title__in=[
            "Ertaga Fizika BSB bo'lib o'tadi", "Kutubxona yangi kitoblar oldi",
        ]).delete()

        # --- Qo'shimcha admin foydalanuvchi ---
        admin_kwargs = {
            "first_name": "Admin",
            "last_name": "Ikkinchi",
            "email": "admin2@example.com",
        }
        if any(f.name == "role" for f in User._meta.get_fields()):
            admin_kwargs["role"] = "admin"

        User.objects.create_superuser(
            ADMIN_USERNAME,
            password=PASSWORD,
            **admin_kwargs,
        )

        # --- O'qituvchilar va fanlar ---
        subjects = {}
        for n, (subj_name, last, first) in enumerate(TEACHERS, start=1):
            t_user = User.objects.create_user(
                f"teacher{n}", password=PASSWORD, first_name=first, last_name=last
            )
            teacher = Teacher.objects.create(user=t_user)
            subject, _ = Subject.objects.get_or_create(name=subj_name)
            subject.teacher = teacher
            subject.save(update_fields=["teacher"])
            subject.groups.add(group)
            subjects[subj_name] = subject

        # --- Asosiy talaba ---
        user = User.objects.create_user(
            "azizbek", password=PASSWORD,
            first_name="Azizbek", last_name="Aliyev", email="azizbek@example.com",
        )
        student = Student.objects.create(
            user=user, student_id="20231045", group=group, course=3,
            phone="+998901234567", address="Toshkent",
        )

        # --- Baholar (eng yangisi ro'yxatda birinchi chiqadi, shuning uchun teskari tartibda) ---
        for subj, score in reversed([
            ("Matematika", 5), ("Dasturlash asoslari", 5), ("Matematika", 5),
            ("Dasturlash asoslari", 5), ("Dasturlash asoslari", 2),
        ]):
            Grade.objects.create(student=student, subject=subjects[subj], score=score)

        # --- Davomat: 94 keldi, 5 qoldirilgan, 3 kechikish = 102 (92%) ---
        statuses = ["present"] * 94 + ["absent"] * 5 + ["late"] * 3
        random.shuffle(statuses)
        subj_list = list(subjects.values())
        for i, st in enumerate(statuses):
            Attendance.objects.create(
                student=student, subject=subj_list[i % 5],
                date=today - timedelta(days=i // 5), status=st,
            )

        # --- Yaqin vazifalar ---
        for subj, title, kind, days in [
            ("Matematika", "Matematika (nazorat ishi)", "control", 2),
            ("Dasturlash asoslari", "Dasturlash (amaliy ish)", "practice", 4),
            ("Ingliz tili", "Ingliz tili (test)", "test", 6),
            ("Fizika", "Fizika (BSB)", "bsb", 1),
        ]:
            Assignment.objects.create(
                subject=subjects[subj], group=group, title=title,
                kind=kind, due_date=today + timedelta(days=days),
            )

        # --- Dars jadvali (Dushanba-Juma) ---
        plan = {
            1: ["Matematika", "Dasturlash asoslari"],
            2: ["Ingliz tili", "Fizika"],
            3: ["Dasturlash asoslari", "Ma'lumotlar bazasi"],
            4: ["Matematika", "Fizika"],
            5: ["Ma'lumotlar bazasi", "Ingliz tili"],
        }
        slots = [(time(9, 0), time(10, 20)), (time(10, 30), time(11, 50))]
        for day, lst in plan.items():
            for (start, end), subj in zip(slots, lst):
                Lesson.objects.create(
                    group=group, subject=subjects[subj], weekday=day,
                    start_time=start, end_time=end, room=str(random.randint(101, 320)),
                )

        # --- Eslatmalar, bildirishnomalar, maqsadlar ---
        Announcement.objects.create(title="Ertaga Fizika BSB bo'lib o'tadi", text="Soat 9:00, 204-xona")
        Announcement.objects.create(title="Kutubxona yangi kitoblar oldi")  # guruhsiz: hamma ko'radi
        Notification.objects.create(user=user, category="grade", title="Yangi baho: Matematika — 5")
        Notification.objects.create(user=user, category="assignment", title="Fizika (BSB) ertaga")
        Notification.objects.create(user=user, category="attendance", title="Siz 1 ta darsni qoldirdingiz")
        Goal.objects.create(student=student, title="O'rtacha bahoni 4.7 ga ko'tarish")
        Goal.objects.create(student=student, title="Davomatni 95% ga yetkazish")

        # --- Reyting uchun boshqa talabalar ---
        for n, fam in enumerate(["Karimov", "Yusupova", "Toshmatov", "Ergasheva"], start=1):
            u = User.objects.create_user(
                f"demo{n}", password=PASSWORD, first_name=f"Talaba{n}", last_name=fam
            )
            st = Student.objects.create(user=u, student_id=f"2023{1050 + n}", group=group, course=3)
            for subj in subj_list:
                Grade.objects.create(student=st, subject=subj, score=random.choice([3, 4, 4, 5, 5]))

        self.stdout.write(self.style.SUCCESS(
            f"Tayyor! Talaba: azizbek | O'qituvchi: teacher1 | Admin: {ADMIN_USERNAME} | Parol: {PASSWORD}"
        ))