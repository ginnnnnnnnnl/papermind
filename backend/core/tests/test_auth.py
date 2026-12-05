from rest_framework.test import APITestCase

from .helpers import make_user


class AuthTests(APITestCase):
    def setUp(self):
        make_user("alice")

    def login(self):
        return self.client.post("/api/auth/login/", {"username": "alice", "password": "testpass123!"},
                                format="json").data

    def test_rotated_refresh_token_cannot_be_reused(self):
        old = self.login()["refresh"]
        first = self.client.post("/api/auth/refresh/", {"refresh": old}, format="json")
        self.assertEqual(first.status_code, 200)
        self.assertIn("refresh", first.data)
        replay = self.client.post("/api/auth/refresh/", {"refresh": old}, format="json")
        self.assertEqual(replay.status_code, 401, "stolen old refresh token must be dead")

    def test_logout_revokes_refresh_token(self):
        tokens = self.login()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        self.assertEqual(self.client.post("/api/auth/logout/", {"refresh": tokens["refresh"]},
                                          format="json").status_code, 205)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/auth/refresh/", {"refresh": tokens["refresh"]},
                                          format="json").status_code, 401)

    def test_register_rejects_weak_password_and_duplicates(self):
        r = self.client.post("/api/auth/register/", {"username": "bob", "password": "123"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/auth/register/", {"username": "alice", "password": "S3curePass!23"}, format="json")
        self.assertEqual(r.status_code, 400)
