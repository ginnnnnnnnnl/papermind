import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


def drop_ownerless_tags(apps, schema_editor):
    # Old tags had no owner, so there is no safe way to assign them to a user.
    # The tag UI was never built, so in practice this table is empty.
    apps.get_model("core", "PaperTag").objects.all().delete()
    apps.get_model("core", "Tag").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(drop_ownerless_tags, migrations.RunPython.noop),
        migrations.AddField(
            model_name="tag",
            name="user",
            field=models.ForeignKey(
                default=None,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="tags",
                to=settings.AUTH_USER_MODEL,
            ),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name="tag",
            name="name",
            field=models.CharField(max_length=100),
        ),
        migrations.AddConstraint(
            model_name="tag",
            constraint=models.UniqueConstraint(fields=("user", "name"), name="uniq_tag_per_user"),
        ),
        migrations.AddField(
            model_name="paper",
            name="status_changed_at",
            field=models.DateTimeField(default=django.utils.timezone.now),
        ),
        migrations.AddField(
            model_name="paper",
            name="attempts",
            field=models.PositiveSmallIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="querylog",
            name="sources",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
