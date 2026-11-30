from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from hub.models import Group, Student


class LoginTests(APITestCase):
    url = "/api/auth/login/"

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "azizbek", email="aziz@example.com", password="test12345",
            first_name="Azizbek", last_name="Aliyev")
        group = Group.objects.create(name="T-1", direction="Dasturiy ta'minot")
        Student.objects.create(user=self.user, student_id="20231045", group=group, course=3)

    def login(self, login, password="test12345"):
        return self.client.post(self.url, {"username": login, "password": password}, format="json")

    def test_login_by_username_returns_tokens_and_role(self):
        r = self.login("azizbek")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        self.assertEqual(data["user"]["role"], "student")

    def test_username_is_case_insensitive(self):
        self.assertEqual(self.login("AZIZBEK").status_code, 200)

    def test_login_key_works_like_username(self):
        r = self.client.post(self.url, {"login": "azizbek", "password": "test12345"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertIn("access", r.json())

    def test_email_and_student_id_do_not_work(self):
        self.assertEqual(self.login("aziz@example.com").status_code, 401)
        self.assertEqual(self.login("20231045").status_code, 401)

    def test_missing_login_is_400(self):
        r = self.client.post(self.url, {"password": "test12345"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_wrong_password_is_401_with_clear_message(self):
        r = self.login("azizbek", "xato-parol")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()["detail"], "Login yoki parol noto'g'ri.")

    def test_unknown_user_is_401(self):
        self.assertEqual(self.login("yoq-odam").status_code, 401)

    def test_inactive_user_is_401(self):
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login("azizbek").status_code, 401)

    def test_empty_body_is_400(self):
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 400)

    def test_me_endpoint_with_token(self):
        access = self.login("azizbek").json()["access"]
        r = self.client.get("/api/auth/me/", HTTP_AUTHORIZATION=f"Bearer {access}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["role"], "student")