"""
End-to-end write + read path (advisor: "demonstrate a functioning PDF upload,
background processing, summarization, and retrieval workflow"), plus upload
validation and failure handling.
"""
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from core.management.commands.sweep_stuck_papers import sweep
from core.models import Chunk, Paper
from core.tasks import claim_paper, process_paper

from .helpers import TempMediaMixin, make_user, pdf_upload

PAGES = [
    "Transformers use self attention to model long range dependencies in text.",
    "Our experiments on the GLUE benchmark show a 4 point accuracy improvement.",
]


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class EndToEndTests(TempMediaMixin, APITestCase):
    def setUp(self):
        self.user = make_user("carol")
        self.client.force_authenticate(self.user)

    def upload(self, pages=PAGES, name="paper.pdf", title="Attention paper"):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post("/api/papers/", {"title": title, "file": pdf_upload(name, pages)},
                                    format="multipart")

    def test_upload_process_summarize_retrieve(self):
        resp = self.upload()
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["status"], "queued")  # response is sent before processing

        paper = Paper.objects.get(pk=resp.data["id"])
        self.assertEqual(paper.status, "ready", paper.error_message)
        self.assertEqual(paper.attempts, 1)
        self.assertEqual(sorted(paper.chunks.values_list("page_no", flat=True)), [1, 2])
        self.assertIn("self attention", paper.summary.abstract_summary)

        status_resp = self.client.get(f"/api/papers/{paper.id}/status/")
        self.assertEqual(status_resp.data["status"], "ready")

        q = self.client.post("/api/query/", {"question": "GLUE benchmark accuracy improvement"},
                             format="json")
        self.assertEqual(q.status_code, 201)
        top = q.data["sources"][0]
        self.assertEqual((top["paper_id"], top["page_no"]), (paper.id, 2))
        self.assertIn("GLUE", q.data["answer"])

    def test_corrupt_pdf_with_valid_header_fails_cleanly(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        bad = SimpleUploadedFile("bad.pdf", b"%PDF-1.4 garbage, no objects", content_type="application/pdf")
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post("/api/papers/", {"file": bad}, format="multipart")
        paper = Paper.objects.get(pk=resp.data["id"])
        self.assertEqual(paper.status, "failed")
        self.assertTrue(paper.error_message)

    def test_reprocess_failed_paper(self):
        paper = Paper.objects.get(pk=self.upload().data["id"])
        Paper.objects.filter(pk=paper.pk).update(status="failed", error_message="boom")
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(f"/api/papers/{paper.id}/reprocess/")
        self.assertEqual(resp.status_code, 202)
        paper.refresh_from_db()
        self.assertEqual(paper.status, "ready")
        # reprocessing a non-failed paper is refused
        self.assertEqual(self.client.post(f"/api/papers/{paper.id}/reprocess/").status_code, 409)


class ChunkingTests(TestCase):
    def test_every_word_is_inside_some_embedded_window(self):
        """Regression: chunks used to exceed MiniLM's 256-token input, leaving gaps."""
        from core.tasks import _chunk_pages
        words = [f"w{i}" for i in range(1000)]
        chunks = list(_chunk_pages([(1, " ".join(words))]))
        covered = set()
        for _, text in chunks:
            ws = text.split()
            self.assertLessEqual(len(ws), 190, "chunk would exceed ~256 tokens")
            covered.update(ws)
        self.assertEqual(covered, set(words))


class UploadValidationTests(TempMediaMixin, APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user("dave"))

    def post(self, f):
        return self.client.post("/api/papers/", {"file": f}, format="multipart")

    def test_rejects_non_pdf_content_even_with_pdf_name(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        resp = self.post(SimpleUploadedFile("evil.pdf", b"MZ\x90\x00 windows exe", content_type="application/pdf"))
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Paper.objects.count(), 0)

    def test_rejects_wrong_extension(self):
        self.assertEqual(self.post(pdf_upload(name="notes.txt")).status_code, 400)

    @override_settings(MAX_UPLOAD_MB=0)
    def test_rejects_oversize(self):
        self.assertEqual(self.post(pdf_upload()).status_code, 400)

    def test_question_validation(self):
        self.assertEqual(self.client.post("/api/query/", {"question": ""}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/query/", {"question": "x" * 1001}, format="json").status_code, 400)
        self.assertEqual(self.client.post("/api/query/", {"question": "hi", "paper_ids": ["a"]},
                                          format="json").status_code, 400)


class ReliabilityTests(TempMediaMixin, TestCase):
    """Advisor: "clarify task-delivery reliability". See the table in core/tasks.py."""

    def setUp(self):
        self.user = make_user("erin")

    def new_paper(self, **kw):
        return Paper.objects.create(user=self.user, file=pdf_upload(pages=PAGES), **kw)

    def test_claim_is_exclusive(self):
        p = self.new_paper()
        self.assertTrue(claim_paper(p.id))
        self.assertFalse(claim_paper(p.id), "second worker must not also claim it")

    def test_duplicate_delivery_processes_once(self):
        p = self.new_paper()
        process_paper.apply(args=[p.id])
        process_paper.apply(args=[p.id])  # same message delivered again
        p.refresh_from_db()
        self.assertEqual((p.status, p.attempts), ("ready", 1))
        self.assertEqual(Chunk.objects.filter(paper=p).count(), 2)

    def test_exhausted_retries_mark_failed_not_stuck(self):
        """Regression: used to stay in `processing` forever."""
        p = self.new_paper()
        with mock.patch("core.tasks.ai.embed_texts", side_effect=TimeoutError("embedding API timeout")) as m:
            process_paper.apply(args=[p.id])
        p.refresh_from_db()
        self.assertEqual(p.status, "failed")
        self.assertIn("embedding API timeout", p.error_message)
        self.assertEqual(m.call_count, 4)  # 1 try + 3 retries

    def test_transient_error_then_success(self):
        p = self.new_paper()
        real = __import__("core.ai", fromlist=["embed_texts"]).embed_texts
        with mock.patch("core.tasks.ai.embed_texts", side_effect=[TimeoutError("blip"), real(["a", "b"])]):
            process_paper.apply(args=[p.id])
        p.refresh_from_db()
        self.assertEqual(p.status, "ready")

    def test_broker_down_at_upload_still_returns_201(self):
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(self.user)
        with mock.patch("core.tasks.process_paper.delay", side_effect=ConnectionError("redis down")):
            with self.captureOnCommitCallbacks(execute=True):
                resp = client.post("/api/papers/", {"file": pdf_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(Paper.objects.get(pk=resp.data["id"]).status, "queued")

    def test_sweeper(self):
        old = timezone.now() - timedelta(hours=2)
        lost_in_queue = self.new_paper(status="queued", status_changed_at=old)
        dead_worker = self.new_paper(status="processing", status_changed_at=old, attempts=1)
        hopeless = self.new_paper(status="processing", status_changed_at=old, attempts=3)
        fresh = self.new_paper(status="processing", attempts=1)

        with mock.patch("core.management.commands.sweep_stuck_papers.enqueue_processing") as enq:
            report = sweep()

        self.assertEqual(report["requeued"], [lost_in_queue.id])
        self.assertEqual(report["reset"], [dead_worker.id])
        self.assertEqual(report["failed"], [hopeless.id])
        self.assertCountEqual([c.args[0] for c in enq.call_args_list], [lost_in_queue.id, dead_worker.id])
        fresh.refresh_from_db()
        self.assertEqual(fresh.status, "processing", "in-progress work must not be touched")

    def test_image_only_pdf_fails_with_clear_message(self):
        p = self.new_paper()
        with mock.patch("core.tasks._extract_pages", return_value=[(1, "  ")]):
            process_paper.apply(args=[p.id])
        p.refresh_from_db()
        self.assertEqual(p.status, "failed")
        self.assertIn("No extractable text", p.error_message)
