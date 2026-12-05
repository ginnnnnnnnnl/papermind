"""Profiles, email at signup, and library chat history (final-demo features)."""
from rest_framework.test import APITestCase

from core.models import QueryLog

from .helpers import TempMediaMixin, make_ready_paper, make_user


class ProfileTests(APITestCase):
    def setUp(self):
        self.alice, self.bob = make_user("alice"), make_user("bob")

    def test_read_and_update_own_profile(self):
        self.client.force_authenticate(self.alice)
        r = self.client.get("/api/me/")
        self.assertEqual((r.status_code, r.data["username"], r.data["display_name"]), (200, "alice", ""))
        r = self.client.patch("/api/me/", {"display_name": "Alice Tan", "affiliation": "AIT, CSSE",
                                           "bio": "Thesis on retrieval.", "email": "Alice@Example.org"},
                              format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual((r.data["display_name"], r.data["email"]), ("Alice Tan", "alice@example.org"))
        self.assertEqual(self.client.get("/api/me/").data["bio"], "Thesis on retrieval.")

    def test_profile_is_only_ever_your_own(self):
        """There is no user id in the URL, so Bob can only ever change Bob."""
        self.client.force_authenticate(self.bob)
        self.client.patch("/api/me/", {"display_name": "Mallory"}, format="json")
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.get("/api/me/").data["display_name"], "")

    def test_email_must_be_unique_and_valid(self):
        self.client.force_authenticate(self.alice)
        self.client.patch("/api/me/", {"email": "a@x.org"}, format="json")
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.patch("/api/me/", {"email": "A@X.ORG"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch("/api/me/", {"email": "not-an-email"}, format="json").status_code, 400)

    def test_limits_on_profile_fields(self):
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.patch("/api/me/", {"bio": "x" * 301}, format="json").status_code, 400)

    def test_register_with_email(self):
        ok = self.client.post("/api/auth/register/", {"username": "carol", "email": "Carol@Uni.ac.th",
                                                      "password": "S3curePass!23"}, format="json")
        self.assertEqual(ok.status_code, 201)
        dup = self.client.post("/api/auth/register/", {"username": "dan", "email": "carol@uni.ac.th",
                                                       "password": "S3curePass!23"}, format="json")
        self.assertEqual(dup.status_code, 400)
        bad = self.client.post("/api/auth/register/", {"username": "erin", "email": "nope",
                                                       "password": "S3curePass!23"}, format="json")
        self.assertEqual(bad.status_code, 400)


class LibraryHistoryTests(TempMediaMixin, APITestCase):
    def setUp(self):
        self.alice, self.bob = make_user("alice"), make_user("bob")
        make_ready_paper(self.alice, "Alice paper", ["graph neural networks for molecules"])

    def test_history_returns_own_library_questions_oldest_first(self):
        self.client.force_authenticate(self.alice)
        for q in ("first question about graphs", "second question about molecules"):
            self.assertEqual(self.client.post("/api/query/", {"question": q}, format="json").status_code, 201)
        r = self.client.get("/api/query/history/")
        self.assertEqual([x["question"] for x in r.data],
                         ["first question about graphs", "second question about molecules"])
        self.assertTrue(r.data[0]["answer"])

    def test_history_is_private(self):
        self.client.force_authenticate(self.alice)
        self.client.post("/api/query/", {"question": "graph neural networks"}, format="json")
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get("/api/query/history/").data, [])

    def test_history_is_capped(self):
        for i in range(25):
            QueryLog.objects.create(user=self.alice, question=f"q{i}", answer="a")
        self.client.force_authenticate(self.alice)
        data = self.client.get("/api/query/history/").data
        self.assertEqual((len(data), data[0]["question"], data[-1]["question"]), (20, "q5", "q24"))

    def test_answer_prompt_asks_for_not_found_instead_of_guessing(self):
        from core import ai
        self.assertIn("not reported in these papers", ai.SYSTEM_PROMPT)
        self.assertIn("do not guess", ai.SYSTEM_PROMPT)
