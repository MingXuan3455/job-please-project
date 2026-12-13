export type Board = "indeed" | "linkedin";
export type Status = "queued" | "running" | "succeeded" | "partial" | "failed" | "cancelled" | "expired";
export type Fit = "Strong" | "Possible" | "Weak";

export interface Run {
  id: string;
  status: Status;
  search_id: string | null;
  processed: number;
  total: number;
  error: string;
}

export interface Posting {
  id: string;
  title: string;
  company: string;
  location: string;
  date_posted: string | null;
  description: string;
  sources: Partial<Record<Board, string>>;
  can_rank: boolean;
}

export interface Search extends Run {
  query: string;
  location: string;
  jobs: Posting[];
  board_errors: Partial<Record<Board, string>>;
  warnings: string[];
}

export interface Assessment {
  fit: Fit;
  summary: string;
  requirements: Array<{
    requirement: string;
    status: "Supported" | "Partial" | "No evidence";
    evidence: string | null;
  }>;
}

export interface Ranking extends Run {
  assessments: Record<string, Assessment>;
  job_errors: Record<string, string>;
}

export interface Dashboard {
  search: Search | null;
  ranking: Ranking | null;
  active_ranking: Run | null;
  region: string;
}

export function isActive(run: Run | null | undefined) {
  return run?.status === "queued" || run?.status === "running";
}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.method && options.method !== "GET") {
    const csrf = document.cookie.split("; ").find((cookie) => cookie.startsWith("csrftoken="));
    if (csrf) headers.set("X-CSRFToken", csrf.slice("csrftoken=".length));
    if (typeof options.body === "string") headers.set("Content-Type", "application/json");
  }
  const response = await fetch(path, { ...options, headers, cache: "no-store" });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    throw new Error(error?.error || (response.status === 413
      ? "Choose a file up to 10 MB."
      : `Job Please could not complete the request (HTTP ${response.status}).`));
  }
  return response.json();
}
