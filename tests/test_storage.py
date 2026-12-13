from datetime import date
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from job_please import storage
from job_please.jobs import Job, SearchResult
from job_please.matching import Assessment, Requirement


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        database = Path(directory) / "cache.sqlite3"
        self.enterContext(patch.object(storage, "connect", partial(storage.connect, database)))

    def test_saves_and_replaces_latest_search(self):
        job = Job(
            id="job-1",
            title="Software Engineer",
            company="Example",
            location="Singapore",
            date_posted=date(2026, 1, 1),
            description="Build Python services.",
            sources={"indeed": "https://example.com/jobs/1"},
        )
        search = SearchResult(
            query="Python", location="Singapore", jobs=[job], errors={}, warnings=[],
        )
        self.assertIsNone(storage.load_search())
        storage.save_search(search)
        self.assertEqual(storage.load_search(), search)

        latest = search.model_copy(update={"query": "FastAPI", "jobs": []})
        storage.save_search(latest)
        self.assertEqual(storage.load_search(), latest)

    def test_assessments_are_scoped_by_resume_and_comparison_key(self):
        assessment = Assessment(
            fit="Strong",
            summary="Has Python experience.",
            requirements=[Requirement(
                requirement="Python", status="Supported", evidence="Built Python services.",
            )],
        )
        revised = assessment.model_copy(update={"summary": "Has relevant backend experience."})
        storage.save_assessment("resume-1", "job-1", "key-1", assessment)
        storage.save_assessment("resume-1", "job-1", "key-2", assessment)
        storage.save_assessment("resume-2", "job-1", "key-1", assessment)
        storage.save_assessment("resume-1", "job-1", "key-1", revised)

        self.assertEqual(storage.load_assessments("resume-1"), {
            ("job-1", "key-1"): revised,
            ("job-1", "key-2"): assessment,
        })
        self.assertEqual(storage.load_assessments("resume-2"), {("job-1", "key-1"): assessment})

        storage.clear_assessments()
        self.assertEqual(storage.load_assessments("resume-1"), {})
        self.assertEqual(storage.load_assessments("resume-2"), {})
