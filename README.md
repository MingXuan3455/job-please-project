# Job Please

Job Please finds listings on Indeed and LinkedIn with JobSpy and ranks them against your resume with Google Gemma 4 26B-A4B on Amazon Bedrock. It runs locally for one user.

## Start the app

With Docker Desktop running, open PowerShell in the project directory and run:

```powershell
docker compose up -d --build
```

Open [Job Please](http://127.0.0.1:8080). React and the Django API share that origin. The API and PostgreSQL stay on the Compose network. Compose runs migrations before starting the API and worker.

## Enable ranking

Job search works without AWS credentials. For ranking, use a Bedrock API key with Mantle inference access. In PowerShell 7, enter the key without echoing it:

```powershell
$env:AWS_BEARER_TOKEN_BEDROCK = Read-Host "Bedrock API key" -MaskInput
docker compose up -d worker
```

Only the worker receives the key. The default model is `google.gemma-4-26b-a4b` in `us-east-1`. To use another supported region, set `AWS_REGION` before running `docker compose up -d` so both the API and worker see it. [AWS model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-4-26b-a4b.html) · [AWS inference permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/inference.html)

## Search and rank

1. Enter a title or keywords, location, date range, and job boards. Search defaults to Singapore. Results include original links, and the app shows when a board returns partial results.
2. Choose or drop in a PDF or DOCX up to 10 MB, or paste your resume. Edit the preview to remove details you want to keep private. The app automatically redacts common email addresses, phone numbers, and links.
3. Select **Rank matches** to send the redacted text and up to 20 unassessed listings to Bedrock. The worker checks each listing separately. Expand a result to see requirements, gaps, and verified resume quotes. Select **Rank matches** again for the next batch.

Refreshing restores the latest search, ranking progress, and saved assessments. The editable resume draft lives in browser memory. PostgreSQL holds the worker's redacted copy until the batch finishes, fails, is cancelled, or expires after one hour. If the worker is stopped when a batch expires, it clears the copy when it restarts. **Clear resume and matches** removes the draft and cached assessments and cancels queued or active ranking. The app keeps job listings. A request already sent to Bedrock may finish there, and the app discards its result.

## Run checks and stop the app

```powershell
docker compose exec -T api python manage.py test job_please --noinput
docker compose logs --tail 50 api worker
docker compose stop
```

PostgreSQL data persists in the Compose volume. The prior SQLite database at `data/job-please.sqlite3`, if present, remains a separate archive. The legacy Streamlit app is still available through `app.py` with `requirements-streamlit.txt`.
