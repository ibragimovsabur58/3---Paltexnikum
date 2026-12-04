import re
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework import status
from rest_framework.test import APITestCase

User = get_user_model()


class AllSwaggerEndpointsTest(APITestCase):
    SCHEMA_URL = "/api/schema/?format=json"

    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.student_user = User.objects.get(username="azizbek")

    def test_all_get_endpoints_return_200_for_student(self):
        """Swagger'dagi barcha GET endpointlar talaba uchun 200 qaytarishini tekshiradi."""
        self.client.force_authenticate(user=self.student_user)

        schema_res = self.client.get(self.SCHEMA_URL)
        self.assertEqual(schema_res.status_code, status.HTTP_200_OK)
        paths = schema_res.json().get("paths", {})

        skip_paths = {"/api/schema/"}
        # Majburiy query parametr talab qiladigan GET endpointlar
        default_params = {
            "/api/search/": {"q": "Matematika"},
        }

        failed = []
        checked = 0

        for raw_path, methods in paths.items():
            if raw_path in skip_paths or "get" not in methods:
                continue

            url = re.sub(r"\{[^}]+\}", "1", raw_path)
            params = default_params.get(raw_path, {})
            res = self.client.get(url, params)
            checked += 1

            if res.status_code != status.HTTP_200_OK:
                failed.append(f"GET {url} -> {res.status_code}: {getattr(res, 'data', '')}")

        self.assertGreater(checked, 0, "Birorta ham GET endpoint topilmadi.")
        self.assertEqual(
            failed,
            [],
            "\n200 qaytarmagan endpointlar:\n" + "\n".join(failed),
        )