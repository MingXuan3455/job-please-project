from collections.abc import Iterable, Mapping
from datetime import date, datetime
import hashlib
import logging
import re
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel

BOARDS = {"indeed": "Indeed", "linkedin": "LinkedIn"}
RESULTS_PER_BOARD = 20
LOG = logging.getLogger(__name__)


class Job(BaseModel):
    id: str
    title: str
    company: str
    location: str
    date_posted: date | None
    description: str
    sources: dict[str, str]


class SearchResult(BaseModel):
    query: str
    location: str
    jobs: list[Job]
    errors: dict[str, str]
    warnings: list[str]


def _text(value: object) -> str:
    return value.replace("\x00", "").strip() if isinstance(value, str) else ""


def _posting_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username:
            return url
    except ValueError:
        pass
    return ""


def _posting_key(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if host == "linkedin.com" or host.endswith(".linkedin.com"):
        job_id = re.search(r"/jobs/view/(?:[^/]*-)?(\d+)/?$", parts.path)
        if job_id:
            return f"linkedin:{job_id[1]}"
    if host == "indeed.com" or ".indeed." in f".{host}":
        job_id = parse_qs(parts.query).get("jk")
        if job_id:
            return f"indeed:{job_id[0]}"
    return f"{host}{parts.path.rstrip('/')}?{parts.query}"


def _date(value: object) -> date | None:
    if isinstance(value, datetime):
        value = value.date()
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def _normalized(value: str) -> str:
    return " ".join(value.casefold().split())


def aggregate(rows: Iterable[tuple[str, Mapping]]) -> list[Job]:
    jobs: dict[str, Job] = {}
    by_posting: dict[tuple[str, str], str] = {}
    by_role: dict[tuple[str, str, str], list[str]] = {}
    for board, row in rows:
        url = _posting_url(_text(row.get("job_url")))
        title = _text(row.get("title"))
        if not url or not title:
            continue
        company = _text(row.get("company"))
        location = _text(row.get("location"))
        description = _text(row.get("description"))
        posted = _date(row.get("date_posted"))
        posting = (board, _posting_key(url))
        role = tuple(_normalized(value) for value in (title, company, location))
        job_id = by_posting.get(posting)
        if job_id is None and all(role):
            candidates = [
                key for key in by_role.get(role, [])
                if board not in jobs[key].sources and (
                    not description or not jobs[key].description
                    or _normalized(description) == _normalized(jobs[key].description)
                )
            ]
            if len(candidates) == 1:
                job_id = candidates[0]
        if job_id is None:
            job_id = hashlib.sha256("|".join(posting).encode()).hexdigest()
            jobs[job_id] = Job(
                id=job_id, title=title, company=company, location=location,
                date_posted=posted, description=description, sources={},
            )
            by_role.setdefault(role, []).append(job_id)
        by_posting[posting] = job_id
        job = jobs[job_id]
        job.sources.setdefault(board, url)
        if len(description) > len(job.description):
            job.description = description
        if posted and (job.date_posted is None or posted > job.date_posted):
            job.date_posted = posted

    return sorted(jobs.values(), key=lambda job: job.date_posted or date.min, reverse=True)


def search_jobs(
    query: str, location: str, country: str, days: int, boards: list[str],
) -> SearchResult:
    from jobspy import scrape_jobs

    rows = []
    errors = {}
    warnings = []
    for board in boards:
        try:
            results = scrape_jobs(
                site_name=board, search_term=query, location=location,
                country_indeed=country, hours_old=days * 24,
                results_wanted=RESULTS_PER_BOARD, fetch_description=True,
                description_format="plain", verbose=0,
            )
            errors.update(results.attrs.get("errors", {}))
            warnings.extend(
                f"{BOARDS[board]} — {message}"
                for message in results.attrs.get("warnings", {}).get(board, [])
            )
            rows.extend((board, row) for row in results.to_dict("records"))
        except Exception:
            LOG.exception("%s search failed", board)
            errors[board] = "The search failed. See the terminal for details."
    return SearchResult(
        query=query, location=location, jobs=aggregate(rows),
        errors=errors, warnings=warnings,
    )
