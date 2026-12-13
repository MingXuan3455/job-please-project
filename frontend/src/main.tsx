import { StrictMode, useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { isActive, request } from "./api";
import type { Assessment, Board, Dashboard, Posting, Run } from "./api";
import "./style.css";

const BOARD_NAMES = { indeed: "Indeed", linkedin: "LinkedIn" };
const FIT_ORDER = { Strong: 0, Possible: 1, Weak: 2 };
const MAX_RESUME = 30_000;

function RunProgress({ run, label }: { run: Run; label: string }) {
  return (
    <div className="progress" role="status">
      <span>{run.status === "queued" ? `${label} queued` : `${label} in progress`}</span>
      <progress aria-label={label} max={Math.max(run.total, 1)} value={run.status === "running" ? run.processed : undefined} />
      {run.status === "running" && <small>{run.processed} of {run.total} checked</small>}
    </div>
  );
}

function JobCard({ job, assessment, error }: { job: Posting; assessment?: Assessment; error?: string }) {
  const label = assessment?.fit ?? (error ? "Retry available" : job.can_rank ? "Awaiting assessment" : "Insufficient detail");
  return (
    <details className="job">
      <summary>
        <span className="job-heading">
          <strong>{job.title}</strong>
          <span>{[job.company || "Company unlisted", job.location, job.date_posted].filter(Boolean).join(" · ")}</span>
        </span>
        <span className={`badge ${assessment?.fit.toLowerCase() ?? ""}`}>{label}</span>
      </summary>
      <div className="job-body">
        {error && <p className="notice">{error}</p>}
        {assessment && (
          <>
            <p>{assessment.summary}</p>
            <ul className="requirements">
              {assessment.requirements.map((item, index) => (
                <li key={index}>
                  <strong>{item.requirement}</strong><small>{item.status}</small>
                  {item.evidence && <blockquote>{item.evidence}</blockquote>}
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="sources">
          {(Object.entries(job.sources) as [Board, string][]).map(([board, url]) => (
            <a key={board} href={url} target="_blank" rel="noreferrer">View on {BOARD_NAMES[board]} ↗</a>
          ))}
        </div>
        {job.description && <details className="description"><summary>Job description</summary><p>{job.description}</p></details>}
      </div>
    </details>
  );
}

function App() {
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [location, setLocation] = useState("Singapore");
  const [country, setCountry] = useState("Singapore");
  const [days, setDays] = useState(7);
  const [boards, setBoards] = useState<Board[]>(["indeed", "linkedin"]);
  const [resume, setResume] = useState("");
  const [resumeNotice, setResumeNotice] = useState("");
  const [showMatches, setShowMatches] = useState(true);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const currentLoad = useRef<AbortController | null>(null);
  const initialized = useRef(false);

  const reload = useCallback(async () => {
    currentLoad.current?.abort();
    const controller = new AbortController();
    currentLoad.current = controller;
    try {
      const next = await request<Dashboard>("/api/searches/latest", { signal: controller.signal });
      if (controller.signal.aborted) return;
      setDashboard(next);
      if (!initialized.current && next.search) {
        setQuery(next.search.query);
        setLocation(next.search.location);
      }
      initialized.current = true;
      setLoadError("");
    } catch (error) {
      if (!controller.signal.aborted) {
        setLoadError(error instanceof Error ? error.message : "Could not load Job Please.");
      }
    }
  }, []);

  const search = dashboard?.search;
  const ranking = dashboard?.ranking;
  const activeRank = dashboard?.active_ranking;
  const searching = isActive(search);
  const rankingNow = isActive(activeRank);

  useEffect(() => {
    void reload();
    return () => currentLoad.current?.abort();
  }, [reload]);

  useEffect(() => {
    if (searching || rankingNow) {
      const timer = window.setInterval(() => void reload(), 2000);
      return () => window.clearInterval(timer);
    }
  }, [reload, searching, rankingNow]);

  async function act(action: () => Promise<void>) {
    setActionError("");
    setBusy(true);
    try {
      await action();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "The request failed.");
    } finally {
      setBusy(false);
    }
  }

  function editResume(text: string) {
    setResume(text);
    setShowMatches(false);
  }

  function upload(file: File) {
    setResumeNotice("");
    setDragging(false);
    void act(async () => {
      if (file.size > 10 * 1024 * 1024) throw new Error("Choose a file up to 10 MB.");
      const body = new FormData();
      body.append("file", file);
      const preview = await request<{ text: string; truncated: boolean }>("/api/resume/preview", { method: "POST", body });
      editResume(preview.text);
      if (preview.truncated) setResumeNotice("The preview is limited to the first 30,000 characters.");
    });
  }

  function submitSearch(event: FormEvent) {
    event.preventDefault();
    void act(async () => {
      await request("/api/searches", {
        method: "POST", body: JSON.stringify({ query, location, country, days, boards }),
      });
      await reload();
    });
  }

  function submitRanking() {
    if (!search) return;
    void act(async () => {
      await request(`/api/searches/${search.id}/rankings`, {
        method: "POST", body: JSON.stringify({ text: resume }),
      });
      setShowMatches(true);
      await reload();
    });
  }

  function clear() {
    void act(async () => {
      await request("/api/resume", { method: "DELETE" });
      setResume("");
      setResumeNotice("");
      setShowMatches(false);
      if (fileInput.current) fileInput.current.value = "";
      await reload();
    });
  }

  const matches = showMatches ? ranking?.assessments ?? {} : {};
  const jobs = search?.jobs ?? [];
  const pending = jobs.filter((job) => job.can_rank && !matches[job.id]).length;
  const assessOrder = (job: Posting) => {
    const match = matches[job.id];
    return match ? FIT_ORDER[match.fit] : job.can_rank ? 3 : 4;
  };
  const sortedJobs = [...jobs].sort((left, right) => assessOrder(left) - assessOrder(right));
  const ready = Boolean(dashboard) && !busy;

  return (
    <main className="page">
      <header className="masthead">
        <div className="brand-mark" aria-hidden="true">j<span>.</span></div>
        <div className="masthead-copy">
          <h1>Job Please</h1>
          <p>Find listings and see how they fit your resume.</p>
        </div>
        <div className="masthead-art" aria-hidden="true"><span /></div>
      </header>
      {loadError && <div className="notice" role="alert">{loadError} <button className="text-button" onClick={() => void reload()}>Retry</button></div>}
      {actionError && <div className="notice" role="alert">{actionError}</div>}
      <div className="workspace">
        <section className="panel" aria-labelledby="search-title">
          <h2 id="search-title">Find jobs</h2>
          <form onSubmit={submitSearch}>
            <label>Job title or keywords<input required maxLength={150} value={query} placeholder="Data engineer" onChange={(event) => setQuery(event.target.value)} /></label>
            <div className="field-row">
              <label>Location<input required maxLength={150} value={location} onChange={(event) => setLocation(event.target.value)} /></label>
              <label>Posted within<select value={days} onChange={(event) => setDays(Number(event.target.value))}>
                {[1, 3, 7, 14, 30].map((value) => <option key={value} value={value}>{value} {value === 1 ? "day" : "days"}</option>)}
              </select></label>
            </div>
            <label>Indeed country<input required={boards.includes("indeed")} disabled={!boards.includes("indeed")} maxLength={80} value={country} onChange={(event) => setCountry(event.target.value)} /></label>
            <fieldset>
              <legend>Job boards</legend>
              <div className="board-options">
                {(Object.keys(BOARD_NAMES) as Board[]).map((board) => (
                  <label key={board}><input type="checkbox" checked={boards.includes(board)} onChange={(event) =>
                    setBoards(event.target.checked ? [...boards, board] : boards.filter((item) => item !== board))
                  } />{BOARD_NAMES[board]}</label>
                ))}
              </div>
            </fieldset>
            <button className="primary" disabled={!ready || searching || !boards.length}>Search jobs</button>
          </form>
        </section>
        <section className="panel" aria-labelledby="resume-title">
          <h2 id="resume-title">Your resume</h2>
          <div className={`drop-zone ${dragging ? "dragging" : ""}`}
            onDragOver={(event) => { event.preventDefault(); if (ready && !rankingNow) setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (ready && !rankingNow && event.dataTransfer.files[0]) upload(event.dataTransfer.files[0]);
            }}>
            <button className="outline" type="button" disabled={!ready || rankingNow} onClick={() => fileInput.current?.click()}>Choose a file</button>
            <span>or drop a PDF or DOCX up to 10 MB</span>
            <input ref={fileInput} type="file" accept=".pdf,.docx" aria-label="Resume file" hidden onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) upload(file);
            }} />
          </div>
          <label>Resume text<textarea value={resume} maxLength={MAX_RESUME} readOnly={rankingNow} placeholder="Preview your upload or paste your resume here" onChange={(event) => editResume(event.target.value)} /></label>
          <p className="hint">Email addresses, phone numbers, and links are redacted before ranking. Remove any other details you want to keep private.</p>
          {resumeNotice && <p className="hint" role="status">{resumeNotice}</p>}
          <button type="button" className="text-button" onClick={clear} disabled={!ready}>Clear resume and matches</button>
        </section>
      </div>
      <section className="results" aria-labelledby="results-title">
        <div className="results-header">
          <div>
            <h2 id="results-title">Search results</h2>
            {search && <p>{search.query} · {search.location}{!searching && ` · ${jobs.length} ${jobs.length === 1 ? "listing" : "listings"}`}</p>}
          </div>
          {pending > 0 && !searching && (
            <button className="primary" type="button" disabled={!ready || !resume.trim() || rankingNow} onClick={submitRanking}>
              Rank matches ({Math.min(pending, 20)})
            </button>
          )}
        </div>
        {!search && <p className="empty">{dashboard ? "Search for a role to see listings here." : "Loading Job Please…"}</p>}
        {search && searching && <RunProgress run={search} label="Search" />}
        {activeRank && <RunProgress run={activeRank} label="Ranking" />}
        {search?.error && <p className="notice" role="alert">{search.error}</p>}
        {showMatches && ranking?.error && <p className="notice" role="alert">{ranking.error}</p>}
        {search && Object.entries(search.board_errors).map(([board, error]) => (
          <p className="notice" key={board}>{BOARD_NAMES[board as Board]} · {error}</p>
        ))}
        {!!search?.warnings.length && <details className="warnings"><summary>Job board warnings ({search.warnings.length})</summary><ul>{search.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></details>}
        {search && !searching && !search.error && !jobs.length && <p className="empty">No listings found. Try other keywords or a longer date range.</p>}
        {pending > 0 && !rankingNow && <p className="hint">{resume.trim()
          ? `Ranking sends the redacted text and listing descriptions to Amazon Bedrock in ${dashboard?.region}.`
          : "Add your resume to rank more listings."}</p>}
        <div className="job-list">
          {sortedJobs.map((job) => <JobCard key={job.id} job={job} assessment={matches[job.id]} error={showMatches ? ranking?.job_errors[job.id] : undefined} />)}
        </div>
      </section>
    </main>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
