from datetime import timedelta
import hashlib

from django.db import connection, transaction
from django.utils import timezone

from job_please.jobs import Job
from job_please.matching import BedrockSettings, has_description
from job_please.models import (
    ACTIVE, CachedAssessment, Kind, RankItem, Run, Status,
)

BATCH_SIZE = 20
RANK_LIFETIME = timedelta(hours=1)
WORKSPACE_LOCK = 72660381


class RankingAlreadyActive(Exception):
    pass


def _lock_workspace():
    # Serialize submissions and clearing even when no active rows exist yet.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [WORKSPACE_LOCK])


def expire_rankings():
    Run.objects.filter(kind=Kind.RANK, status__in=ACTIVE, deadline__lte=timezone.now()).update(
        status=Status.EXPIRED, resume_text="", claim_token=None, lease_until=None,
        error="The ranking expired. Submit your resume again to rank the remaining jobs.",
    )


@transaction.atomic
def enqueue_search(parameters):
    _lock_workspace()
    active = Run.objects.filter(kind=Kind.SEARCH, status__in=ACTIVE).first()
    if active is not None:
        return active
    return Run.objects.create(kind=Kind.SEARCH, parameters=parameters, total=len(parameters["boards"]))


def cached_assessments(fingerprint, listings, settings):
    if not fingerprint:
        return {}
    keys = {
        listing.posting_id: settings.cache_key(Job.model_validate(listing.posting))
        for listing in listings
    }
    cached = CachedAssessment.objects.filter(resume_fingerprint=fingerprint, posting_id__in=keys)
    return {
        row.posting_id: row.assessment
        for row in cached
        if keys[row.posting_id] == row.comparison_key
    }


@transaction.atomic
def enqueue_ranking(search, resume):
    _lock_workspace()
    expire_rankings()
    fingerprint = hashlib.sha256(resume.encode()).hexdigest()
    active = Run.objects.filter(kind=Kind.RANK, status__in=ACTIVE).first()
    if active is not None:
        if active.search_id == search.id and active.resume_fingerprint == fingerprint:
            return active
        raise RankingAlreadyActive

    settings = BedrockSettings.from_environment()
    listings = list(search.listings.all())
    cached = cached_assessments(fingerprint, listings, settings)
    pending = [
        listing for listing in listings
        if listing.posting_id not in cached and has_description(Job.model_validate(listing.posting))
    ][:BATCH_SIZE]
    run = Run.objects.create(
        kind=Kind.RANK, search=search, total=len(pending),
        status=Status.QUEUED if pending else Status.SUCCEEDED,
        parameters={"region": settings.region, "model": settings.model},
        resume_fingerprint=fingerprint, resume_text=resume if pending else "",
        deadline=timezone.now() + RANK_LIFETIME if pending else None,
    )
    RankItem.objects.bulk_create([
        RankItem(run=run, listing=listing, comparison_key=settings.cache_key(Job.model_validate(listing.posting)))
        for listing in pending
    ])
    return run


@transaction.atomic
def clear_resume():
    _lock_workspace()
    rankings = Run.objects.filter(kind=Kind.RANK)
    rankings.filter(status__in=ACTIVE).update(status=Status.CANCELLED, error="")
    rankings.update(resume_text="", resume_fingerprint="", claim_token=None, lease_until=None)
    CachedAssessment.objects.all().delete()
