"""
python manage.py sweep_stuck_papers

Safety net for lost Celery tasks. Run it every few minutes (cron, Windows
Task Scheduler, or Celery beat). It is idempotent -- running it twice is harmless.

  queued     longer than PAPER_QUEUED_TIMEOUT_MIN      -> re-enqueue
             (broker was down at upload, or the message was lost)
  processing longer than PAPER_PROCESSING_TIMEOUT_MIN  -> back to queued + re-enqueue,
             or `failed` once it has used PAPER_MAX_ATTEMPTS
             (worker died mid-task and the message wasn't redelivered)
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Paper
from core.tasks import enqueue_processing


def sweep(now=None):
    now = now or timezone.now()
    report = {"requeued": [], "reset": [], "failed": []}

    queued_cutoff = now - timedelta(minutes=settings.PAPER_QUEUED_TIMEOUT_MIN)
    for pid in Paper.objects.filter(status="queued", status_changed_at__lt=queued_cutoff) \
                            .values_list("id", flat=True):
        # bump the timestamp so we don't re-enqueue it again on the next sweep
        Paper.objects.filter(pk=pid, status="queued").update(status_changed_at=now)
        enqueue_processing(pid)
        report["requeued"].append(pid)

    proc_cutoff = now - timedelta(minutes=settings.PAPER_PROCESSING_TIMEOUT_MIN)
    stuck = Paper.objects.filter(status="processing", status_changed_at__lt=proc_cutoff)
    for p in stuck:
        if p.attempts >= settings.PAPER_MAX_ATTEMPTS:
            if Paper.objects.filter(pk=p.pk, status="processing").update(
                status="failed", status_changed_at=now,
                error_message=f"Processing timed out after {p.attempts} attempts.",
            ):
                report["failed"].append(p.pk)
        elif Paper.objects.filter(pk=p.pk, status="processing").update(
            status="queued", status_changed_at=now,
        ):
            enqueue_processing(p.pk)
            report["reset"].append(p.pk)
    return report


class Command(BaseCommand):
    help = "Re-enqueue or fail papers stuck in queued/processing."

    def handle(self, *args, **opts):
        r = sweep()
        self.stdout.write(
            f"requeued={r['requeued']} reset={r['reset']} failed={r['failed']}"
        )
