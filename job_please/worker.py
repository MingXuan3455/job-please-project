from datetime import timedelta
import logging
import os
from threading import Event, Thread
import uuid

import httpx
from django.db import connections, transaction
from django.db.models import Q
from django.utils import timezone

from job_please.jobs import Job, search_jobs
from job_please.matching import BedrockError, BedrockSettings, InvalidAssessment, compare
from job_please.models import CachedAssessment, Kind, Listing, RankItem, Run, Status
from job_please.runs import expire_rankings

LOG = logging.getLogger(__name__)
LEASE = timedelta(seconds=60)
HEARTBEAT_SECONDS = 15


@transaction.atomic
def claim():
    expire_rankings()
    now = timezone.now()
    run = (
        Run.objects.select_for_update(skip_locked=True)
        .filter(Q(status=Status.QUEUED) | Q(status=Status.RUNNING, lease_until__lte=now))
        .order_by("created_at").first()
    )
    if run:
        run.status = Status.RUNNING
        run.claim_token = uuid.uuid4()
        run.lease_until = now + LEASE
        run.save(update_fields=["status", "claim_token", "lease_until"])
    return run


def owned(run):
    now = timezone.now()
    return Run.objects.filter(
        pk=run.pk, status=Status.RUNNING, claim_token=run.claim_token, lease_until__gt=now,
    ).filter(Q(deadline__isnull=True) | Q(deadline__gt=now))


def heartbeat(run, stopped):
    try:
        while not stopped.wait(HEARTBEAT_SECONDS):
            try:
                if not owned(run).update(lease_until=timezone.now() + LEASE):
                    break
            except Exception:
                LOG.warning("Could not renew lease for run %s", run.pk)
                connections.close_all()
    finally:
        connections.close_all()


def finish(current, status, error=""):
    current.status = status
    current.error = error
    current.resume_text = ""
    current.claim_token = None
    current.lease_until = None
    current.save(update_fields=["status", "error", "resume_text", "claim_token", "lease_until"])


def board_message(message):
    if "429" in message:
        return "The board rate-limited a request."
    return "The board could not fulfill a request."


def perform_search(run):
    result = search_jobs(**run.parameters)
    with transaction.atomic():
        current = owned(run).select_for_update().first()
        if current is None:
            return
        Listing.objects.bulk_create([
            Listing(search=current, posting_id=job.id, position=index, posting=job.model_dump(mode="json"))
            for index, job in enumerate(result.jobs)
        ])
        current.processed = current.total
        current.board_errors = {board: board_message(message) for board, message in result.errors.items()}
        current.warnings = [
            f"{warning.split(' — ', 1)[0]}: {board_message(warning)}"
            for warning in result.warnings
        ]
        current.save(update_fields=["processed", "board_errors", "warnings"])
        if not result.jobs and set(run.parameters["boards"]).issubset(result.errors):
            finish(current, Status.FAILED, "The selected boards could not complete the search.")
        else:
            status = Status.PARTIAL if result.errors or result.warnings else Status.SUCCEEDED
            finish(current, status)


@transaction.atomic
def record_assessment(run, item, assessment, error):
    current = owned(run).select_for_update().first()
    if current is None:
        return False
    if assessment is not None:
        CachedAssessment.objects.update_or_create(
            resume_fingerprint=current.resume_fingerprint, posting_id=item.listing.posting_id,
            comparison_key=item.comparison_key, defaults={"assessment": assessment.model_dump(mode="json")},
        )
    item.done = True
    item.error = error
    item.save(update_fields=["done", "error"])
    current.processed += 1
    current.save(update_fields=["processed"])
    return True


def perform_ranking(run):
    token = os.getenv("AWS_BEARER_TOKEN_BEDROCK", "").strip()
    if not token:
        raise BedrockError("Configure AWS_BEARER_TOKEN_BEDROCK for the worker and retry.")
    settings = BedrockSettings(**run.parameters)
    items = list(run.items.filter(done=False).select_related("listing").order_by("listing__position"))
    with httpx.Client(timeout=httpx.Timeout(90, connect=10)) as client:
        for item in items:
            if not owned(run).exists():
                return
            job = Job.model_validate(item.listing.posting)
            if item.comparison_key != settings.cache_key(job):
                raise BedrockError("The matching configuration changed. Submit the ranking again.")
            try:
                assessment = compare(client, settings, token, run.resume_text, job)
            except InvalidAssessment:
                saved = record_assessment(run, item, None, "Bedrock returned an unusable assessment.")
            else:
                saved = record_assessment(run, item, assessment, "")
            if not saved:
                return
    with transaction.atomic():
        current = owned(run).select_for_update().first()
        if current:
            failures = current.items.exclude(error="").count()
            status = Status.SUCCEEDED
            if failures:
                status = Status.FAILED if failures == current.total else Status.PARTIAL
            finish(current, status, "Some jobs could not be assessed. Retry the remaining jobs." if failures else "")


@transaction.atomic
def fail(run, message):
    current = owned(run).select_for_update().first()
    if current:
        status = Status.FAILED
        if current.kind == Kind.RANK and current.items.filter(done=True, error="").exists():
            status = Status.PARTIAL
        finish(current, status, message)


def process(run):
    stopped = Event()
    renewal = Thread(target=heartbeat, args=(run, stopped), daemon=True)
    renewal.start()
    try:
        if run.kind == Kind.SEARCH:
            perform_search(run)
        else:
            perform_ranking(run)
    except BedrockError as error:
        fail(run, str(error))
    except Exception:
        LOG.error("Unexpected error processing %s run %s", run.kind, run.pk)
        fail(run, "The worker could not finish this run. Try again.")
    finally:
        stopped.set()
        renewal.join()
