import hashlib
import os

import httpx
import streamlit as st

from job_please import storage
from job_please.jobs import BOARDS, RESULTS_PER_BOARD, Job, search_jobs
from job_please.matching import (
    FIT_ORDER, Assessment, BedrockError, BedrockSettings, InvalidAssessment,
    compare, has_description,
)
from job_please.resume import MAX_RESUME_CHARS, extract_resume, redact_contacts

BATCH_SIZE = 20


def load_upload(upload_key: str, editor_key: str) -> None:
    upload = st.session_state[upload_key]
    st.session_state[editor_key] = ""
    st.session_state.pop("resume_notice", None)
    if upload is None:
        return
    try:
        text = redact_contacts(extract_resume(upload.name, upload.getvalue()))
    except Exception:
        st.session_state.resume_notice = "Could not read this file. Paste the resume text below."
        return
    if not text.strip():
        st.session_state.resume_notice = "No text was found. Paste the resume text below."
    elif len(text) > MAX_RESUME_CHARS:
        st.session_state.resume_notice = "The preview shows the first 30,000 characters."
    st.session_state[editor_key] = text[:MAX_RESUME_CHARS]


def clear_resume() -> None:
    storage.clear_assessments()
    version = st.session_state.get("resume_version", 0)
    st.session_state.pop(f"resume_text_{version}", None)
    st.session_state.pop("resume_notice", None)
    st.session_state.pop("ranking_feedback", None)
    st.session_state.resume_version = version + 1
    st.session_state.resume_cleared = True


def resume_panel() -> str:
    st.header("Resume")
    version = st.session_state.get("resume_version", 0)
    editor_key = f"resume_text_{version}"
    upload_key = f"resume_file_{version}"
    st.file_uploader(
        "Drop a PDF or DOCX", type=["pdf", "docx"], key=upload_key,
        on_change=load_upload, args=(upload_key, editor_key),
    )
    if notice := st.session_state.get("resume_notice"):
        st.info(notice)
    draft = st.text_area(
        "Resume text", key=editor_key, height=200, max_chars=MAX_RESUME_CHARS,
        placeholder="Preview your upload or paste your resume here",
    )
    resume = redact_contacts(draft).strip()
    st.caption("Email addresses, phone numbers, and links are redacted automatically. Remove any other personal details before ranking.")
    if draft and resume != draft.strip():
        with st.expander("Text sent to Bedrock"):
            st.text(resume)
    st.button("Clear resume and cached matches", on_click=clear_resume)
    if st.session_state.pop("resume_cleared", False):
        st.success("Resume and local match history cleared.")
    return resume


def search_panel() -> None:
    st.header("Find jobs")
    with st.form("job_search"):
        query = st.text_input("Job title or keywords", placeholder="Data engineer")
        location = st.text_input("Location", value="Singapore")
        country = st.text_input("Indeed country", value="Singapore")
        days = st.selectbox("Posted within", [1, 3, 7, 14, 30], index=2, format_func=lambda n: f"{n} days" if n > 1 else "1 day")
        boards = st.multiselect("Job boards", list(BOARDS), default=list(BOARDS), format_func=BOARDS.get)
        submitted = st.form_submit_button("Search jobs", type="primary")

    if submitted:
        if not query.strip() or not location.strip() or not boards or ("indeed" in boards and not country.strip()):
            st.error("Enter keywords, a location, and at least one board. Indeed also needs a country.")
            return
        with st.spinner("Searching job boards and fetching descriptions…"):
            result = search_jobs(query.strip(), location.strip(), country.strip(), days, boards)
            storage.save_search(result)


def rank_jobs(
    jobs: list[Job], resume: str, resume_id: str, settings: BedrockSettings, token: str,
) -> None:
    progress = st.progress(0, text=f"Checking {len(jobs)} jobs with Bedrock…")
    failed = []
    error_message = None
    completed = 0
    try:
        with httpx.Client(timeout=httpx.Timeout(90, connect=10)) as client:
            for index, job in enumerate(jobs, start=1):
                try:
                    result = compare(client, settings, token, resume, job)
                except InvalidAssessment:
                    failed.append(job.title)
                else:
                    storage.save_assessment(resume_id, job.id, settings.cache_key(job), result)
                    completed += 1
                progress.progress(index / len(jobs), text=f"Checked {index} of {len(jobs)} jobs")
    except BedrockError as error:
        error_message = str(error)
    finally:
        progress.empty()
    st.session_state.ranking_feedback = (completed, failed, error_message)
    st.rerun()


def render_job(job: Job, result: Assessment | None) -> None:
    if result:
        status = result.fit
    else:
        status = "Awaiting assessment" if has_description(job) else "Insufficient detail"
    with st.expander(f"{job.title} · {job.company or 'Company unlisted'} · {status}"):
        posted = job.date_posted.isoformat() if job.date_posted else "Date unlisted"
        st.text(f"{job.location or 'Location unlisted'} · {posted}")
        for board, url in job.sources.items():
            st.link_button(f"View on {BOARDS[board]}", url)
        if result:
            st.text(result.summary)
            for requirement in result.requirements:
                st.text(f"{requirement.status} — {requirement.requirement}")
                if requirement.evidence:
                    st.text(f"“{requirement.evidence}”")
        if job.description:
            with st.popover("Job description"):
                st.text(job.description)


def show_results(resume: str, settings: BedrockSettings) -> None:
    search = storage.load_search()
    if search is None:
        return
    st.header("Results")
    st.text(f"{len(search.jobs)} listings for {search.query} · {search.location}")
    for board, message in search.errors.items():
        st.warning(f"{BOARDS.get(board, board)} search failed.")
        with st.expander("Error details"):
            st.text(message)
    if search.warnings:
        with st.expander(f"Job board warnings ({len(search.warnings)})"):
            for warning in search.warnings:
                st.text(warning)
    if not search.jobs:
        if not search.errors:
            st.info("No jobs found. Try different keywords or a longer date range.")
        return

    assessments = {}
    if resume:
        resume_id = hashlib.sha256(resume.encode()).hexdigest()
        cached = storage.load_assessments(resume_id)
        for job in search.jobs:
            result = cached.get((job.id, settings.cache_key(job)))
            if result:
                assessments[job.id] = result
        feedback = st.session_state.pop("ranking_feedback", None)
        if feedback:
            completed, failed, error_message = feedback
            if completed:
                st.success(f"Saved {completed} new assessments.")
            if error_message:
                st.error(error_message)
            if failed:
                st.warning(f"{len(failed)} jobs received unusable assessments. Run ranking again to retry.")
                for title in failed:
                    st.text(title)
        pending = [
            job for job in search.jobs if job.id not in assessments and has_description(job)
        ][:BATCH_SIZE]
        token = os.getenv("AWS_BEARER_TOKEN_BEDROCK", "").strip()
        if pending:
            if token:
                st.caption(
                    f"Ranking sends your redacted resume and {len(pending)} job descriptions "
                    f"to Amazon Bedrock in {settings.region}."
                )
            else:
                st.caption("Set AWS_BEARER_TOKEN_BEDROCK before starting the app to enable ranking.")
            if st.button(f"Rank matches ({len(pending)})", type="primary", disabled=not token):
                rank_jobs(pending, resume, resume_id, settings, token)
    else:
        st.caption("Add a resume to rank these jobs.")

    def sort_order(job: Job) -> int:
        if job.id in assessments:
            return FIT_ORDER[assessments[job.id].fit]
        return 3 if has_description(job) else 4

    for job in sorted(search.jobs, key=sort_order):
        render_job(job, assessments.get(job.id))


def main() -> None:
    st.set_page_config(page_title="Job Please", page_icon="🔎", layout="wide")
    st.title("Job Please")
    st.write("Find job listings and see how they fit your resume.")

    resume_column, search_column = st.columns(2, gap="large")
    with resume_column:
        resume = resume_panel()
    with search_column:
        search_panel()
    show_results(resume, BedrockSettings.from_environment())


if __name__ == "__main__":
    main()
