"""
python manage.py reembed_chunks

Re-computes embeddings for every chunk not made by the current model
(e.g. after switching EMBEDDING_BACKEND from hash to local). Chunks from
another model are ignored by retrieval until this runs.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from core import ai
from core.models import Chunk


class Command(BaseCommand):
    help = "Re-embed chunks created with a different embedding model."

    def handle(self, *args, **opts):
        target = ai.embedding_model_id()
        stale = Chunk.objects.exclude(embedding_model=target).order_by("id")
        total = stale.count()
        done = 0
        while True:
            batch = list(Chunk.objects.exclude(embedding_model=target).order_by("id")[:64])
            if not batch:
                break
            vecs = ai.embed_texts([c.text for c in batch])
            with transaction.atomic():
                for c, v in zip(batch, vecs):
                    c.embedding, c.embedding_model = v, target
                Chunk.objects.bulk_update(batch, ["embedding", "embedding_model"])
            done += len(batch)
            self.stdout.write(f"{done}/{total}")
        self.stdout.write(self.style.SUCCESS(f"Re-embedded {done} chunk(s) with {target}"))
