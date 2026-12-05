"""
User-data isolation (proposal Section 5.3.2; advisor: "provide evidence that
user isolation is enforced and tested").

Pattern for every test: Alice owns the data, Bob attacks it.
Each test also checks the POSITIVE case (Alice can access it), so a test can't
pass just because the endpoint is broken for everyone.
"""
from rest_framework import status
from rest_framework.test import APITestCase

from core.models import Note, Paper, Tag

from .helpers import TempMediaMixin, make_ready_paper, make_user


class PaperEndpointIsolationTests(TempMediaMixin, APITestCase):
    def setUp(self):
        self.alice = make_user("alice")
        self.bob = make_user("bob")
        self.paper = make_ready_paper(self.alice, "Alice private paper", ["alice text"])
        self.paper.status = "failed"  # so /reprocess/ is a valid action for the owner
        self.paper.save()

    def _as(self, user):
        self.client.force_authenticate(user)

    def test_matrix_bob_gets_404_alice_succeeds(self):
        pid = self.paper.id
        cases = [
            ("get",    f"/api/papers/{pid}/",            None,              200),
            ("patch",  f"/api/papers/{pid}/",            {"title": "pwned"}, 200),
            ("get",    f"/api/papers/{pid}/status/",     None,              200),
            ("get",    f"/api/papers/{pid}/file/",       None,              200),
            ("post",   f"/api/papers/{pid}/reprocess/",  None,              202),
        ]
        for method, url, body, alice_code in cases:
            with self.subTest(method=method, url=url):
                self._as(self.bob)
                resp = getattr(self.client, method)(url, body, format="json")
                self.assertEqual(resp.status_code, 404, f"Bob {method} {url}")
                self.assertNotIn("Alice private paper", str(getattr(resp, "data", "")))

        self.paper.refresh_from_db()
        self.assertEqual(self.paper.title, "Alice private paper", "Bob's PATCH must not apply")

        for method, url, body, alice_code in cases:
            with self.subTest(owner=True, method=method, url=url):
                self._as(self.alice)
                if url.endswith("/reprocess/"):
                    Paper.objects.filter(pk=pid).update(status="failed")
                resp = getattr(self.client, method)(url, body, format="json")
                self.assertEqual(resp.status_code, alice_code, f"Alice {method} {url}")

    def test_bob_cannot_delete(self):
        self._as(self.bob)
        self.assertEqual(self.client.delete(f"/api/papers/{self.paper.id}/").status_code, 404)
        self.assertTrue(Paper.objects.filter(pk=self.paper.id).exists())
        self._as(self.alice)
        self.assertEqual(self.client.delete(f"/api/papers/{self.paper.id}/").status_code, 204)

    def test_list_only_shows_own_papers(self):
        make_ready_paper(self.bob, "Bob paper", ["bob text"])
        self._as(self.alice)
        titles = [p["title"] for p in self.client.get("/api/papers/").data]
        self.assertEqual(titles, ["Alice private paper"])

    def test_404_for_missing_and_foreign_ids_is_identical(self):
        """ID-enumeration resistance: 'not yours' looks exactly like 'doesn't exist'."""
        self._as(self.bob)
        foreign = self.client.get(f"/api/papers/{self.paper.id}/")
        missing = self.client.get("/api/papers/999999/")
        self.assertEqual(foreign.status_code, missing.status_code)
        self.assertEqual(foreign.data, missing.data)

    def test_file_download_returns_actual_pdf_to_owner(self):
        self._as(self.alice)
        resp = self.client.get(f"/api/papers/{self.paper.id}/file/")
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertTrue(b"".join(resp.streaming_content).startswith(b"%PDF-"))

    def test_no_public_media_route(self):
        """
        Regression: /media/<path> used to serve any PDF with no auth at all.
        Must check under DEBUG=True: Django's static() helper only adds the
        route in DEBUG, and the test runner forces DEBUG=False -- a plain GET
        here would pass even with the leak present.
        """
        import importlib

        from django.test import override_settings
        from django.urls import Resolver404, clear_url_caches, resolve

        import papermind.urls
        try:
            with override_settings(DEBUG=True):
                importlib.reload(papermind.urls)
                clear_url_caches()
                with self.assertRaises(Resolver404):
                    resolve("/media/" + self.paper.file.name, urlconf=papermind.urls)
        finally:
            importlib.reload(papermind.urls)
            clear_url_caches()

        self._as(self.alice)
        self.assertNotIn("file", self.client.get(f"/api/papers/{self.paper.id}/").data,
                         "serializer must not expose a raw storage URL")


class UnauthenticatedTests(APITestCase):
    def test_every_endpoint_requires_auth(self):
        for method, url in [("get", "/api/papers/"), ("post", "/api/papers/"),
                            ("get", "/api/papers/1/"), ("get", "/api/papers/1/file/"),
                            ("get", "/api/papers/1/status/"), ("get", "/api/notes/"),
                            ("post", "/api/query/")]:
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url).status_code, 401)


class NoteIsolationTests(TempMediaMixin, APITestCase):
    def setUp(self):
        self.alice = make_user("alice")
        self.bob = make_user("bob")
        self.paper = make_ready_paper(self.alice, "A", ["x"])
        self.note = Note.objects.create(paper=self.paper, user=self.alice, content="alice secret note")

    def test_bob_cannot_read_list_or_attach_notes(self):
        self.client.force_authenticate(self.bob)
        self.assertEqual(self.client.get(f"/api/notes/{self.note.id}/").status_code, 404)
        self.assertEqual(self.client.get("/api/notes/").data, [])
        resp = self.client.post("/api/notes/", {"paper": self.paper.id, "content": "hi"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Note.objects.filter(user=self.bob).count(), 0)

    def test_alice_can(self):
        self.client.force_authenticate(self.alice)
        self.assertEqual(self.client.get(f"/api/notes/{self.note.id}/").status_code, 200)
        resp = self.client.post("/api/notes/", {"paper": self.paper.id, "content": "more"}, format="json")
        self.assertEqual(resp.status_code, 201)


class QueryIsolationTests(TempMediaMixin, APITestCase):
    """
    RAG isolation: the strongest version of the test. Bob asks a question whose
    words match Alice's chunk EXACTLY -- the best possible retrieval bait --
    and we assert on the retrieved chunk ids, not on the answer wording.
    """
    BAIT = "photonic lattice cryogenic resonance experiment results"

    def setUp(self):
        self.alice = make_user("alice")
        self.bob = make_user("bob")
        self.a_paper = make_ready_paper(self.alice, "Alice secret", [f"{self.BAIT}. Alice found X=42."])
        self.b_paper = make_ready_paper(self.bob, "Bob unrelated", ["gardening tomatoes in spring"])
        self.a_chunk_ids = set(self.a_paper.chunks.values_list("id", flat=True))

    def ask(self, user, **body):
        self.client.force_authenticate(user)
        resp = self.client.post("/api/query/", {"question": self.BAIT, **body}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data

    def test_positive_control_alice_retrieves_her_chunk(self):
        data = self.ask(self.alice)
        self.assertEqual(data["sources"][0]["chunk_id"], min(self.a_chunk_ids))

    def test_bob_never_retrieves_alices_chunks(self):
        data = self.ask(self.bob)
        retrieved = {s["chunk_id"] for s in data["sources"]}
        self.assertTrue(retrieved, "Bob should still get his own (irrelevant) chunk")
        self.assertFalse(retrieved & self.a_chunk_ids)
        self.assertNotIn("X=42", data["answer"])

    def test_bob_scoping_to_alices_paper_id_gets_nothing(self):
        data = self.ask(self.bob, paper_ids=[self.a_paper.id])
        self.assertEqual(data["sources"], [])
        self.assertNotIn("X=42", data["answer"])

    def test_unprocessed_papers_are_not_searched(self):
        Paper.objects.filter(pk=self.a_paper.pk).update(status="processing")
        self.assertEqual(self.ask(self.alice)["sources"], [])


class TagOwnershipTests(APITestCase):
    def test_tags_are_per_user(self):
        alice, bob = make_user("alice"), make_user("bob")
        Tag.objects.create(user=alice, name="grant-X")
        Tag.objects.create(user=bob, name="grant-X")  # used to violate global unique
        self.assertEqual(Tag.objects.filter(name="grant-X").count(), 2)
