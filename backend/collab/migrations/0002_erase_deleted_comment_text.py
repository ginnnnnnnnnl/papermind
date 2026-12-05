from django.db import migrations


def erase_deleted_text(apps, schema_editor):
    """Comments deleted BEFORE this change still have their text in the
    database. Erase it, except where open reports are awaiting review or a
    moderator hid it (same rules as Comment.erase_if_deleted)."""
    Comment = apps.get_model("collab", "Comment")
    (Comment.objects.filter(is_deleted=True, is_hidden=False)
        .exclude(reports__resolved=False)
        .exclude(body="")
        .update(body=""))


class Migration(migrations.Migration):
    dependencies = [("collab", "0001_initial")]
    operations = [migrations.RunPython(erase_deleted_text, migrations.RunPython.noop)]
