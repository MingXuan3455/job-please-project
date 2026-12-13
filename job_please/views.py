import json
import logging
from typing import Literal

from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from job_please.jobs import Job
from job_please.matching import BedrockSettings, has_description
from job_please.models import ACTIVE, USABLE_SEARCH, Kind, Listing, Run
from job_please.resume import MAX_RESUME_CHARS, MAX_UPLOAD_BYTES, extract_resume, redact_contacts
from job_please.runs import RankingAlreadyActive, cached_assessments, clear_resume, enqueue_ranking, enqueue_search

LOG = logging.getLogger(__name__)


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=150)
    location: str = Field(default="Singapore", min_length=1, max_length=150)
    country: str = Field(default="Singapore", max_length=80)
    days: Literal[1, 3, 7, 14, 30] = 7
    boards: list[Literal["indeed", "linkedin"]] = Field(
        default_factory=lambda: ["indeed", "linkedin"], min_length=1, max_length=2,
    )


def error(message, status=400):
    return JsonResponse({"error": message}, status=status)


def csrf_failure(request, reason=""):
    return error("Could not verify this request. Reload Job Please and try again.", 403)


def clean_text(text):
    return redact_contacts(text.replace("\x00", "")).strip()


@require_POST
def resume_preview(request):
    upload = request.FILES.get("file")
    if upload is None:
        return error("Choose a PDF or DOCX file.")
    if upload.size > MAX_UPLOAD_BYTES:
        return error("Choose a file up to 10 MB.", 413)
    try:
        text = clean_text(extract_resume(upload.name, upload.read()))
    except Exception:
        LOG.info("A resume upload could not be read.")
        return error("Could not read this file. Paste your resume text instead.", 422)
    if not text:
        return error("No readable text was found. Paste your resume text instead.", 422)
    return JsonResponse({"text": text[:MAX_RESUME_CHARS], "truncated": len(text) > MAX_RESUME_CHARS})


@require_POST
def search_create(request):
    try:
        data = SearchInput.model_validate_json(request.body)
    except ValidationError:
        return error("Enter valid keywords, location, date range, and job boards.")
    if "\x00" in data.query + data.location + data.country or ("indeed" in data.boards and not data.country):
        return error("Enter a valid location and Indeed country.")
    data.boards = list(dict.fromkeys(data.boards))
    return JsonResponse({"id": enqueue_search(data.model_dump()).id}, status=202)


@require_POST
def ranking_create(request, search_id):
    search = Run.objects.filter(pk=search_id, kind=Kind.SEARCH).first()
    if search is None:
        return error("Search not found.", 404)
    if search.status not in USABLE_SEARCH:
        return error("Wait for the search to finish before ranking.", 409)
    try:
        payload = json.loads(request.body)
        text = payload.get("text") if isinstance(payload, dict) else None
        resume = clean_text(text) if isinstance(text, str) and len(text) <= MAX_RESUME_CHARS else ""
        if len(resume) > MAX_RESUME_CHARS:
            resume = ""
        resume.encode("utf-8")
    except (ValueError, UnicodeError):
        resume = ""
    if not resume:
        return error("Enter resume text up to 30,000 characters.")
    try:
        run = enqueue_ranking(search, resume)
    except RankingAlreadyActive:
        return error("Another ranking is in progress. Wait for it to finish before starting a new one.", 409)
    return JsonResponse({"id": run.id}, status=202)


@require_http_methods(["DELETE"])
def resume_clear(request):
    clear_resume()
    return JsonResponse({"cleared": True})


def serialize_run(run):
    return {
        "id": run.id, "kind": run.kind, "status": run.status, "search_id": run.search_id,
        "processed": run.processed, "total": run.total, "error": run.error,
    }


def serialize_search(run):
    return {
        **serialize_run(run), "query": run.parameters["query"], "location": run.parameters["location"],
        "board_errors": run.board_errors, "warnings": run.warnings,
        "jobs": [
            {**listing.posting, "can_rank": has_description(Job.model_validate(listing.posting))}
            for listing in run.listings.all()
        ],
    }


def serialize_ranking(run):
    matches = {}
    if run.resume_fingerprint:
        matches = cached_assessments(
            run.resume_fingerprint, Listing.objects.filter(search_id=run.search_id),
            BedrockSettings(**run.parameters),
        )
    return {
        **serialize_run(run), "assessments": matches,
        "job_errors": dict(run.items.exclude(error="").values_list("listing__posting_id", "error")),
    }


@require_GET
@ensure_csrf_cookie
@never_cache
def latest_search(request):
    search = Run.objects.filter(kind=Kind.SEARCH).order_by("-created_at").first()
    ranking = search.rankings.exclude(resume_fingerprint="").order_by("-created_at").first() if search else None
    active_ranking = Run.objects.filter(kind=Kind.RANK, status__in=ACTIVE).first()
    return JsonResponse({
        "search": serialize_search(search) if search else None,
        "ranking": serialize_ranking(ranking) if ranking else None,
        "active_ranking": serialize_run(active_ranking) if active_ranking else None,
        "region": BedrockSettings.from_environment().region,
    })


@require_GET
@never_cache
def run_detail(request, run_id):
    run = Run.objects.filter(pk=run_id).first()
    if run is None:
        return error("Run not found.", 404)
    if run.kind == Kind.SEARCH:
        return JsonResponse(serialize_search(run))
    return JsonResponse(serialize_ranking(run))
