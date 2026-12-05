"""Deleting a paper removes everything stored for it (participant P1 asked
whether deletion really removes stored content: PS3 user research)."""
import os

from rest_framework.test import APITestCase

from core.models import Chunk, Paper

from .helpers import TempMediaMixin, make_ready_paper, make_user


class PaperDeletionTests(TempMediaMixin, APITestCase):
    def test_delete_removes_rows_and_the_pdf_file(self):
        alice = make_user("alice")
        paper = make_ready_paper(alice, "Draft to delete", ["chunk one", "chunk two"])
        path = paper.file.path
        self.assertTrue(os.path.exists(path))

        self.client.force_authenticate(alice)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.delete(f"/api/papers/{paper.id}/")
        self.assertEqual(resp.status_code, 204)

        self.assertFalse(Paper.objects.filter(pk=paper.id).exists())
        self.assertFalse(Chunk.objects.filter(paper_id=paper.id).exists())
        self.assertFalse(os.path.exists(path), "the stored PDF must be removed from disk")
