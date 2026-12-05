"""
EmbeddingField: one field class, two storage backends.

- Postgres (settings.USE_PGVECTOR=True): a real pgvector `vector(384)` column,
  so cosine-distance search runs inside the database.
- SQLite (local smoke tests): a JSON list, and similarity is computed in Python.

Why a dedicated module: the original code picked VectorField *or* a JSONField
subclass at import time, so `makemigrations` wrote a different migration
depending on which DB you happened to run it on (and the SQLite-generated one
created a dimensionless `vector` column that crashed on Postgres). This class
always deconstructs to `core.fields.EmbeddingField(dimensions=...)`, so the
same migration file works on both databases.
"""
from django.conf import settings
from django.db import models

EMBEDDING_DIM = 384  # all-MiniLM-L6-v2 output size

if getattr(settings, "USE_PGVECTOR", False):
    from pgvector.django import VectorField as _Base
else:
    _Base = models.JSONField


class EmbeddingField(_Base):
    def __init__(self, *args, dimensions=EMBEDDING_DIM, **kwargs):
        self.dimensions = dimensions
        if _Base is models.JSONField:
            kwargs.setdefault("default", list)
            super().__init__(*args, **kwargs)
        else:
            super().__init__(*args, dimensions=dimensions, **kwargs)

    def deconstruct(self):
        name, _path, args, kwargs = super().deconstruct()
        kwargs.pop("default", None)
        kwargs["dimensions"] = self.dimensions
        return name, "core.fields.EmbeddingField", args, kwargs
