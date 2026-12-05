"""Shared test helpers: users, real (tiny) PDFs, and a temp MEDIA_ROOT."""
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from core import ai
from core.models import Chunk, Paper


def make_user(username):
    return User.objects.create_user(username=username, password="testpass123!")


def make_pdf_bytes(pages):
    """Build a minimal but valid multi-page PDF whose text pypdf can extract."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 11 Tf 40 760 Td ({safe}) Tj ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content_id = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def pdf_upload(name="paper.pdf", pages=("Hello world.",)):
    return SimpleUploadedFile(name, make_pdf_bytes(pages), content_type="application/pdf")


def make_ready_paper(user, title, chunk_texts):
    """A processed paper with real (hash) embeddings -- skips the pipeline."""
    paper = Paper.objects.create(user=user, title=title, status="ready",
                                 file=pdf_upload(f"{title[:20]}.pdf"))
    for i, (text, vec) in enumerate(zip(chunk_texts, ai.embed_texts(chunk_texts)), 1):
        Chunk.objects.create(paper=paper, text=text, embedding=vec, page_no=i,
                             embedding_model=ai.embedding_model_id())
    return paper


class TempMediaMixin:
    """Each test class writes uploads into a throwaway MEDIA_ROOT."""
    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.mkdtemp()
        cls._media_override = override_settings(MEDIA_ROOT=cls._media)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)
