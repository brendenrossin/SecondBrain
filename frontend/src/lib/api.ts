import type {
  ActionItemWithSource,
  AskRequest,
  BriefingResponse,
  CalendarEvent,
  CaptureResponse,
  Citation,
  ConversationSummary,
  Conversation,
  EntityWithSource,
  NoteMetadata,
  NoteSuggestions,
  TaskResponse,
  TaskCategory,
  TaskUpdateRequest,
  FeedResponse,
  FeedVote,
  CostSummaryResponse,
  DailyCostsResponse,
  AdminStatsResponse,
  TraceEntry,
  WikiIngestResponse,
  WikiJobStatusResponse,
  WikiSaveResponse,
  WikiSuggestion,
} from "./types";

const BASE = "/api/v1";

/** A non-2xx response. `detail` is FastAPI's error detail when the body had one. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly body: string
  ) {
    super(`API error ${status}: ${body}`);
    this.name = "ApiError";
  }

  get detail(): string | undefined {
    try {
      const parsed: unknown = JSON.parse(this.body);
      if (parsed && typeof parsed === "object" && "detail" in parsed) {
        const { detail } = parsed as { detail: unknown };
        return typeof detail === "string" ? detail : undefined;
      }
    } catch {
      // not JSON
    }
    return undefined;
  }
}

async function fetchJSON<T>(
  url: string,
  init?: RequestInit,
  timeoutMs = 30_000
): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      ...init,
      signal: init?.signal ?? controller.signal,
    });
    if (!res.ok) {
      const text = await res.text().catch(() => "");
      throw new ApiError(res.status, text);
    }
    return res.json();
  } finally {
    clearTimeout(timeout);
  }
}

// --- Chat ---

export interface StreamCallbacks {
  onCitations: (citations: Citation[]) => void;
  onToken: (token: string) => void;
  onDone: (data: { conversation_id: string; retrieval_label: string; wiki_suggestion?: WikiSuggestion | null }) => void;
  onError: (error: Error) => void;
}

export async function askStream(
  req: AskRequest,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch(`${BASE}/ask/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });

  if (!res.ok) {
    const text = await res.text().catch(() => "");
    callbacks.onError(new Error(`API error ${res.status}: ${text}`));
    return;
  }

  const reader = res.body?.getReader();
  if (!reader) {
    callbacks.onError(new Error("No response body"));
    return;
  }

  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "";

  let receivedDone = false;
  let receivedError = false;

  function processLines(lines: string[]) {
    for (const rawLine of lines) {
      // Strip \r from CRLF line endings (sse_starlette uses \r\n)
      const line = rawLine.replace(/\r$/, "");
      if (line === "") {
        // Blank line signals end of event per SSE spec — reset event type
        currentEvent = "";
      } else if (line.startsWith("event: ")) {
        currentEvent = line.slice(7).trim();
      } else if (line.startsWith("data: ")) {
        const data = line.slice(6);
        try {
          if (currentEvent === "citations") {
            callbacks.onCitations(JSON.parse(data));
          } else if (currentEvent === "token") {
            callbacks.onToken(JSON.parse(data));
          } else if (currentEvent === "done") {
            receivedDone = true;
            callbacks.onDone(JSON.parse(data));
          } else if (currentEvent === "error") {
            receivedError = true;
            const err = JSON.parse(data);
            callbacks.onError(new Error(err.message || "Stream error"));
            return;
          }
        } catch {
          // non-JSON data for token events
          if (currentEvent === "token") {
            callbacks.onToken(data);
          }
        }
      }
    }
  }

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() || "";
    processLines(lines);
  }

  // Flush decoder and process any remaining buffered data
  buffer += decoder.decode();
  if (buffer) {
    processLines(buffer.split("\n"));
  }

  // Stream ended without a done event — something went wrong
  if (!receivedDone && !receivedError) {
    callbacks.onError(
      new Error("Connection lost — the response was interrupted before completing")
    );
  }
}

// --- Conversations ---

export async function getConversations(): Promise<ConversationSummary[]> {
  return fetchJSON(`${BASE}/conversations`);
}

export async function getConversation(id: string): Promise<Conversation> {
  return fetchJSON(`${BASE}/conversations/${id}`);
}

export async function deleteConversation(id: string): Promise<void> {
  await fetch(`${BASE}/conversations/${id}`, { method: "DELETE" });
}

// --- Tasks ---

export async function getTasks(filters?: {
  category?: string;
  completed?: boolean;
  sub_project?: string;
}): Promise<TaskResponse[]> {
  const params = new URLSearchParams();
  if (filters?.category) params.set("category", filters.category);
  if (filters?.completed !== undefined)
    params.set("completed", String(filters.completed));
  if (filters?.sub_project) params.set("sub_project", filters.sub_project);
  const qs = params.toString();
  return fetchJSON(`${BASE}/tasks${qs ? `?${qs}` : ""}`);
}

export async function getUpcomingTasks(days = 7): Promise<TaskResponse[]> {
  return fetchJSON(`${BASE}/tasks/upcoming?days=${days}`);
}

export async function getTaskCategories(): Promise<TaskCategory[]> {
  return fetchJSON(`${BASE}/tasks/categories`);
}

export async function updateTask(
  req: TaskUpdateRequest
): Promise<TaskResponse> {
  return fetchJSON(`${BASE}/tasks/update`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
}

// --- Briefing ---

export async function getBriefing(): Promise<BriefingResponse> {
  return fetchJSON(`${BASE}/briefing`);
}

// --- Feed ---

export async function getFeed(): Promise<FeedResponse> {
  return fetchJSON(`${BASE}/feed`);
}

/**
 * Fire-and-forget: a failed click record must never block opening the link.
 * Prefers sendBeacon, which survives the page navigating away; falls back to a
 * keepalive fetch when beacon is missing, refuses (returns false) or throws.
 */
export function recordFeedClick(
  itemId: number,
  nav: Pick<Navigator, "sendBeacon"> | undefined = typeof navigator === "undefined"
    ? undefined
    : navigator
): void {
  const url = `${BASE}/feed/${itemId}/click`;
  try {
    // Called as a method so `this` stays bound to the navigator.
    if (typeof nav?.sendBeacon === "function" && nav.sendBeacon(url)) return;
  } catch {
    // fall through to fetch
  }
  try {
    void fetch(url, { method: "POST", keepalive: true }).catch(() => {});
  } catch {
    // never propagate
  }
}

/** Set 👍/👎, or clear it with "none". Resolves to the vote now stored. */
export async function voteFeedItem(
  itemId: number,
  vote: FeedVote | "none"
): Promise<{ vote: FeedVote | null }> {
  return fetchJSON(`${BASE}/feed/${itemId}/vote`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vote }),
  });
}

/** Start a save-to-vault job; poll it with `wikiIngestStatus`. 409 = saved or in progress. */
export async function saveFeedItem(itemId: number): Promise<WikiIngestResponse> {
  return fetchJSON(`${BASE}/feed/${itemId}/save`, { method: "POST" });
}

// --- Index ---

export async function getIndexStats(): Promise<{
  vector_count: number;
  lexical_count: number;
}> {
  return fetchJSON(`${BASE}/index/stats`);
}

export async function triggerExtraction(): Promise<{ status: string }> {
  return fetchJSON(`${BASE}/extract`, { method: "POST" });
}

export async function getMetadata(path: string): Promise<NoteMetadata> {
  return fetchJSON(`${BASE}/metadata/${encodeURIComponent(path)}`);
}

export async function getSuggestions(
  path: string
): Promise<NoteSuggestions> {
  return fetchJSON(`${BASE}/suggestions/${encodeURIComponent(path)}`);
}

export async function listMetadata(
  offset = 0,
  limit = 200
): Promise<NoteMetadata[]> {
  return fetchJSON(`${BASE}/metadata?offset=${offset}&limit=${limit}`);
}

export async function listEntities(
  entityType?: string
): Promise<{ entities: EntityWithSource[]; total: number }> {
  const qs = entityType ? `?entity_type=${entityType}` : "";
  return fetchJSON(`${BASE}/entities${qs}`);
}

export async function listActionItems(): Promise<{
  action_items: ActionItemWithSource[];
  total: number;
}> {
  return fetchJSON(`${BASE}/action-items`);
}

// --- Admin ---

export async function getCostSummary(
  period: "week" | "month" | "all" = "week"
): Promise<CostSummaryResponse> {
  return fetchJSON(`${BASE}/admin/costs?period=${period}`);
}

export async function getDailyCosts(days = 30): Promise<DailyCostsResponse> {
  return fetchJSON(`${BASE}/admin/costs/daily?days=${days}`);
}

export async function getAdminStats(): Promise<AdminStatsResponse> {
  return fetchJSON(`${BASE}/admin/stats`);
}

export interface SyncStatusResponse {
  last_sync: string | null;
  status: "ok" | "stale" | "failed" | "unknown";
  hours_ago?: number;
  error?: string;
}

export async function getSyncStatus(): Promise<SyncStatusResponse> {
  return fetchJSON(`${BASE}/admin/sync-status`);
}

export async function getTraces(params?: {
  limit?: number;
  usage_type?: string;
  status?: string;
  since?: string;
}): Promise<TraceEntry[]> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.usage_type) qs.set("usage_type", params.usage_type);
  if (params?.status) qs.set("status", params.status);
  if (params?.since) qs.set("since", params.since);
  const q = qs.toString();
  return fetchJSON(`${BASE}/admin/traces${q ? `?${q}` : ""}`);
}

export async function getTraceGroup(traceId: string): Promise<TraceEntry[]> {
  return fetchJSON(`${BASE}/admin/traces/${traceId}`);
}

// --- Events ---

export async function getEvents(
  start: string,
  end: string
): Promise<CalendarEvent[]> {
  return fetchJSON(`${BASE}/events?start=${start}&end=${end}`);
}

// --- Settings ---

export interface CategoryConfig {
  name: string;
  sub_projects: Record<string, string>;
}

export async function getCategories(): Promise<CategoryConfig[]> {
  return fetchJSON(`${BASE}/settings/categories`);
}

export async function updateCategories(categories: CategoryConfig[]): Promise<CategoryConfig[]> {
  return fetchJSON(`${BASE}/settings/categories`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ categories }),
  });
}

// --- Capture ---

export async function captureText(text: string): Promise<CaptureResponse> {
  return fetchJSON(`${BASE}/capture`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
}

// --- Warmup ---

export function warmupOllama(): void {
  fetch(`${BASE}/warmup`, { method: "POST" }).catch((e: unknown) => console.warn("Ollama warmup request failed", e));
}

// --- Wiki (Knowledge Library) ---

export async function wikiIngest(url: string): Promise<WikiIngestResponse> {
  return fetchJSON(`${BASE}/wiki/ingest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });
}

export async function wikiIngestStatus(jobId: string): Promise<WikiJobStatusResponse> {
  return fetchJSON(`${BASE}/wiki/ingest/${jobId}`);
}

export async function wikiSaveAnswer(req: {
  conversation_id: string;
  answer_text: string;
  query: string;
  citations: string[];
}): Promise<WikiSaveResponse> {
  return fetchJSON(`${BASE}/wiki/save`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
  });
}
