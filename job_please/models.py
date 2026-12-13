import uuid

from django.db import models
from django.db.models import Q


class Kind(models.TextChoices):
    SEARCH = "search"
    RANK = "rank"


class Status(models.TextChoices):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


ACTIVE = (Status.QUEUED, Status.RUNNING)
USABLE_SEARCH = (Status.SUCCEEDED, Status.PARTIAL)


class Run(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kind = models.CharField(max_length=8, choices=Kind)
    status = models.CharField(max_length=10, choices=Status, default=Status.QUEUED)
    search = models.ForeignKey("self", on_delete=models.CASCADE, null=True, related_name="rankings")
    parameters = models.JSONField(default=dict)
    resume_text = models.TextField(default="")
    resume_fingerprint = models.CharField(max_length=64, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    deadline = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    claim_token = models.UUIDField(null=True)
    processed = models.PositiveIntegerField(default=0)
    total = models.PositiveIntegerField(default=0)
    error = models.TextField(default="")
    board_errors = models.JSONField(default=dict)
    warnings = models.JSONField(default=list)

    class Meta:
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["kind", "-created_at"]),
        ]
        constraints = [
            models.UniqueConstraint(fields=["kind"], condition=Q(status__in=ACTIVE), name="one_active_run_per_kind"),
        ]


class Listing(models.Model):
    search = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="listings")
    posting_id = models.CharField(max_length=64)
    position = models.PositiveIntegerField()
    posting = models.JSONField()

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["search", "posting_id"], name="one_posting_per_search"),
        ]


class RankItem(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="items")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE)
    comparison_key = models.CharField(max_length=64)
    done = models.BooleanField(default=False)
    error = models.TextField(default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "listing"], name="one_rank_item_per_listing"),
        ]


class CachedAssessment(models.Model):
    resume_fingerprint = models.CharField(max_length=64)
    posting_id = models.CharField(max_length=64)
    comparison_key = models.CharField(max_length=64)
    assessment = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["resume_fingerprint", "posting_id", "comparison_key"],
                name="one_cached_assessment_per_input",
            ),
        ]
