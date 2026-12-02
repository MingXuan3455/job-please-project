from contextlib import closing
from pathlib import Path
import sqlite3

from job_please.jobs import SearchResult
from job_please.matching import Assessment

DATABASE = Path(__file__).resolve().parents[1] / "data" / "job-please.sqlite3"


def connect(path: Path = DATABASE) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA secure_delete = ON")
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS latest_search (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            result TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS assessments (
            resume_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            comparison_key TEXT NOT NULL,
            assessment TEXT NOT NULL,
            PRIMARY KEY (resume_id, job_id, comparison_key)
        );
    """)
    return connection


def save_search(result: SearchResult) -> None:
    with closing(connect()) as db, db:
        db.execute("REPLACE INTO latest_search VALUES (1, ?)", (result.model_dump_json(),))


def load_search() -> SearchResult | None:
    with closing(connect()) as db:
        row = db.execute("SELECT result FROM latest_search WHERE id = 1").fetchone()
    return SearchResult.model_validate_json(row[0]) if row else None


def load_assessments(resume_id: str) -> dict[tuple[str, str], Assessment]:
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT job_id, comparison_key, assessment FROM assessments WHERE resume_id = ?",
            (resume_id,),
        ).fetchall()
    return {(job, key): Assessment.model_validate_json(value) for job, key, value in rows}


def save_assessment(resume_id: str, job_id: str, key: str, result: Assessment) -> None:
    with closing(connect()) as db, db:
        db.execute(
            "REPLACE INTO assessments VALUES (?, ?, ?, ?)",
            (resume_id, job_id, key, result.model_dump_json()),
        )


def clear_assessments() -> None:
    with closing(connect()) as db, db:
        db.execute("DELETE FROM assessments")
