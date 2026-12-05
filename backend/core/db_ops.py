"""Migration helpers that only run on Postgres (no-ops on SQLite)."""
from django.db import migrations


def _create_vector_extension(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("CREATE EXTENSION IF NOT EXISTS vector")


def _noop(apps, schema_editor):
    pass


def CreateVectorExtension():
    """Must run before any table with a `vector` column is created."""
    return migrations.RunPython(_create_vector_extension, _noop)


def _create_hnsw(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute(
            "CREATE INDEX IF NOT EXISTS chunk_embedding_hnsw "
            "ON core_chunk USING hnsw (embedding vector_cosine_ops)"
        )


def _drop_hnsw(apps, schema_editor):
    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("DROP INDEX IF EXISTS chunk_embedding_hnsw")


def CreateHnswIndex():
    """Approximate-nearest-neighbour index so cosine search stays fast as the
    library grows (otherwise every query is a full scan of core_chunk)."""
    return migrations.RunPython(_create_hnsw, _drop_hnsw)
