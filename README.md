# Job Please

Job Please searches Indeed and LinkedIn with JobSpy and ranks the listings against your resume with Google Gemma 4 26B-A4B on Amazon Bedrock.

## Run locally

From the project directory in PowerShell with Python 3.12 installed:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open [Job Please](http://127.0.0.1:8501). The app binds to localhost. The search defaults to Singapore, and the location and Indeed country are editable.

## Enable Bedrock ranking

Set `AWS_BEARER_TOKEN_BEDROCK` to an Amazon Bedrock API key for a principal with Mantle inference access. In PowerShell 7, you can enter it without echoing it or putting it into command history:

```powershell
$env:AWS_BEARER_TOKEN_BEDROCK = Read-Host "Bedrock API key" -MaskInput
$env:AWS_REGION = "us-east-1"
.\.venv\Scripts\python.exe -m streamlit run app.py
```

The app defaults to `us-east-1` and model `google.gemma-4-26b-a4b`. It uses Chat Completions on the model's Bedrock Mantle `/openai/v1` route. The AWS model card lists supported regions. The `AmazonBedrockMantleInferenceAccess` managed policy is one way to grant the required access. [AWS model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-4-26b-a4b.html) · [AWS inference permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/inference.html)

## Use the app

1. Upload a PDF or DOCX up to 10 MB, or paste text. Review the editable preview and remove personal details you prefer to keep local. The app redacts common email addresses, phone numbers, and links.
2. Search for jobs using a title or keywords, location, date range, and one or both job boards. The app requests up to 20 listings per board, merges clear duplicates, and keeps the links. It shows errors for individual boards.
3. Click **Rank matches** to send the redacted resume and up to 20 unassessed listings with usable descriptions to Bedrock. Each listing uses one API call. If more listings remain, click again to rank the next batch. Assessments show the fit label and highlight supported requirements, partial evidence, and gaps in the resume.

The resume file and text stay in the browser session and app memory until you clear the resume or end the session. SQLite keeps the latest search and completed assessments in `data/job-please.sqlite3`. Cached assessments can contain resume quotes. **Clear resume and cached matches** removes the current resume and all saved assessments from the app.
