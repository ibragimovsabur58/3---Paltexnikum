import re
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from hub.models import Assignment, Attendance, Group, Student, Subject, Submission

User = get_user_model()


class AllSwaggerEndpointsTest(APITestCase):
    SCHEMA_URL = "/api/schema/?format=json"

    STUDENT_ONLY_PREFIXES = (
        "/api/assignments",
        "/api/attendance",
        "/api/chat",
        "/api/dashboard",
        "/api/goals",
        "/api/grades",
        "/api/rating",
        "/api/schedule",
        "/api/search",
    )

    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.student_user = User.objects.filter(username="azizbek").first()
        cls.teacher_user = User.objects.filter(username="teacher1").first()
        cls.admin_user = (
            User.objects.filter(username="admin2").first()
            or User.objects.filter(is_superuser=True).first()
            or User.objects.filter(is_staff=True).first()
            or User.objects.create_superuser(
                username="testadmin",
                password="testpassword123",
                email="testadmin@example.com",
            )
        )

    def _get_schema_paths(self):
        schema_res = self.client.get(self.SCHEMA_URL)
        self.assertEqual(schema_res.status_code, status.HTTP_200_OK)
        return schema_res.json().get("paths", {})

    def _expected_status_for_role(self, raw_path, role):
        if raw_path.startswith("/api/admin/"):
            return status.HTTP_200_OK if role == "admin" else status.HTTP_403_FORBIDDEN

        if raw_path.startswith("/api/teacher/"):
            return status.HTTP_200_OK if role == "teacher" else status.HTTP_403_FORBIDDEN

        if raw_path.startswith(self.STUDENT_ONLY_PREFIXES):
            return status.HTTP_200_OK if role == "student" else status.HTTP_403_FORBIDDEN

        return status.HTTP_200_OK

    def _check_role_get_endpoints(self, user, role):
        self.assertIsNotNone(user, f"Test uchun '{role}' foydalanuvchi topilmadi.")
        self.client.force_authenticate(user=user)
        paths = self._get_schema_paths()

        skip_paths = {"/api/schema/"}
        default_params = {
            "/api/search/": {"q": "Matematika"},
        }
        missing_ok_paths = {"/api/notifications/{id}/"}

        failed = []
        checked = 0

        for raw_path, methods in paths.items():
            if raw_path in skip_paths or "get" not in methods:
                continue

            url = re.sub(r"\{[^}]+\}", "1", raw_path)
            params = default_params.get(raw_path, {})
            res = self.client.get(url, params)
            checked += 1

            expected = self._expected_status_for_role(raw_path, role)
            allowed_statuses = {expected}
            if expected == status.HTTP_200_OK and raw_path in missing_ok_paths:
                allowed_statuses.add(status.HTTP_404_NOT_FOUND)

            if res.status_code not in allowed_statuses:
                failed.append(
                    f"GET {url} -> {res.status_code} (kutildi: {sorted(allowed_statuses)}): {getattr(res, 'data', '')}"
                )

        self.assertGreater(checked, 0, "Birorta ham GET endpoint topilmadi.")
        self.assertEqual(
            failed,
            [],
            f"\n[{role}] Kutilmagan javob qaytargan endpointlar:\n" + "\n".join(failed),
        )

    def test_student_get_endpoints_and_role_guards(self):
        self._check_role_get_endpoints(self.student_user, "student")

    def test_teacher_get_endpoints_and_role_guards(self):
        self._check_role_get_endpoints(self.teacher_user, "teacher")

    def test_admin_get_endpoints_and_role_guards(self):
        self._check_role_get_endpoints(self.admin_user, "admin")


class WriteEndpointsTest(APITestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.student_user = User.objects.get(username="azizbek")
        cls.student = Student.objects.get(user=cls.student_user)
        cls.teacher_user = User.objects.get(username="teacher1")
        cls.admin_user = (
            User.objects.filter(username="admin2").first()
            or User.objects.filter(is_superuser=True).first()
        )
        cls.subject = Subject.objects.get(teacher=cls.teacher_user.teacher)
        cls.assignment = Assignment.objects.filter(subject=cls.subject).first()
        cls.submission = Submission.objects.create(
            assignment=cls.assignment,
            student=cls.student,
            comment="Tayyor topshiriq",
        )

    def test_teacher_attendance_post_and_role_guard(self):
        payload = {
            "subject": self.subject.id,
            "date": timezone.localdate().isoformat(),
            "records": [{"student": self.student.id, "status": "present"}],
        }

        # Talaba kira olmasligi kerak
        self.client.force_authenticate(user=self.student_user)
        res_student = self.client.post("/api/teacher/attendance/", payload, format="json")
        self.assertEqual(res_student.status_code, status.HTTP_403_FORBIDDEN)

        # O'qituvchi davomat yoza olishi kerak
        self.client.force_authenticate(user=self.teacher_user)
        res_teacher = self.client.post("/api/teacher/attendance/", payload, format="json")
        self.assertEqual(res_teacher.status_code, status.HTTP_200_OK)
        self.assertEqual(res_teacher.data.get("count"), 1)
        self.assertTrue(
            Attendance.objects.filter(
                student=self.student,
                subject=self.subject,
                date=payload["date"],
                status="present",
            ).exists()
        )

    def test_teacher_submission_grade_patch(self):
        self.client.force_authenticate(user=self.teacher_user)
        res = self.client.patch(
            f"/api/submissions/{self.submission.id}/grade/",
            {"score": 5, "teacher_comment": "A'lo"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data.get("score"), 5)
        self.assertEqual(res.data.get("teacher_comment"), "A'lo")

    def test_teacher_classes_students_and_submissions_endpoints(self):
        self.client.force_authenticate(user=self.teacher_user)

        res_classes = self.client.get("/api/teacher/classes/")
        self.assertEqual(res_classes.status_code, status.HTTP_200_OK)
        self.assertIn("results", res_classes.data)

        res_students = self.client.get(
            "/api/teacher/students/",
            {"group": self.student.group_id, "search": self.student_user.username},
        )
        self.assertEqual(res_students.status_code, status.HTTP_200_OK)
        student_ids = [item["id"] for item in res_students.data.get("results", [])]
        self.assertIn(self.student.id, student_ids)

        self.assertIsNotNone(self.assignment)
        res_subs = self.client.get(
            f"/api/teacher/assignments/{self.assignment.id}/submissions/"
        )
        self.assertEqual(res_subs.status_code, status.HTTP_200_OK)
        sub_ids = [item["id"] for item in res_subs.data.get("results", [])]
        self.assertIn(self.submission.id, sub_ids)

    def test_admin_group_and_user_create_patch_and_delete(self):
        # Talaba admin endpointga kira olmasligi kerak
        self.client.force_authenticate(user=self.student_user)
        res_forbidden = self.client.post(
            "/api/admin/groups/", {"name": "T-24-02"}, format="json"
        )
        self.assertEqual(res_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Admin guruh va foydalanuvchi yarata olishi kerak
        self.client.force_authenticate(user=self.admin_user)
        res_group = self.client.post(
            "/api/admin/groups/", {"name": "T-24-02"}, format="json"
        )
        self.assertEqual(res_group.status_code, status.HTTP_201_CREATED)
        group_id = res_group.data["id"]
        self.assertTrue(Group.objects.filter(id=group_id, name="T-24-02").exists())

        # Guruhni ko'rish va tahrirlash
        res_group_get = self.client.get(f"/api/admin/groups/{group_id}/")
        self.assertEqual(res_group_get.status_code, status.HTTP_200_OK)

        res_group_patch = self.client.patch(
            f"/api/admin/groups/{group_id}/",
            {"direction": "Backend muhandisligi"},
            format="json",
        )
        self.assertEqual(res_group_patch.status_code, status.HTTP_200_OK)
        self.assertEqual(res_group_patch.data.get("direction"), "Backend muhandisligi")

        res_user = self.client.post(
            "/api/admin/users/",
            {
                "username": "new_student_test",
                "password": "testpassword123",
                "first_name": "Test",
                "last_name": "Talaba",
                "role": "student",
                "group": group_id,
            },
            format="json",
        )
        self.assertEqual(res_user.status_code, status.HTTP_201_CREATED)
        created_id = res_user.data["id"]

        res_patch = self.client.patch(
            f"/api/admin/users/{created_id}/",
            {"first_name": "Yangilangan", "is_active": False},
            format="json",
        )
        self.assertEqual(res_patch.status_code, status.HTTP_200_OK)
        self.assertEqual(res_patch.data.get("first_name"), "Yangilangan")
        self.assertFalse(res_patch.data.get("is_active"))

        # Talabasi bor guruhni o'chirishda 400 xato qaytishi kerak
        res_delete_protected = self.client.delete(f"/api/admin/groups/{group_id}/")
        self.assertEqual(res_delete_protected.status_code, status.HTTP_400_BAD_REQUEST)

        # Talabani o'chirgach, bo'sh guruhni o'chirish 204 qaytishi kerak
        self.client.delete(f"/api/admin/users/{created_id}/")
        res_delete_group = self.client.delete(f"/api/admin/groups/{group_id}/")
        self.assertEqual(res_delete_group.status_code, status.HTTP_204_NO_CONTENT)