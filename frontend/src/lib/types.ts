// Mirrors src/secondbrain/models.py

export interface Citation {
  note_path: string;
  note_title: string;
  heading_path: string[];
  chunk_id: string;
  snippet: string;
  similarity_score: number;
  rerank_score: number;
}

export interface AskRequest {
  query: string;
  conversation_id?: string | null;
  top_n?: number;
  provider?: "anthropic" | "openai" | "local";
}

export interface AskResponse {
  answer: string;
  conversation_id: string;
  citations: Citation[];
  retrieval_label: string;
}

export interface ConversationMessage {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
}

export interface ConversationSummary {
  conversation_id: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  preview: string;
}

export interface Conversation {
  conversation_id: string;
  messages: ConversationMessage[];
}

export interface TaskResponse {
  text: string;
  category: string;
  sub_project: string;
  due_date: string;
  completed: boolean;
  status: "open" | "in_progress" | "done";
  days_open: number;
  first_date: string;
  latest_date: string;
  appearance_count: number;
}

export interface TaskUpdateRequest {
  text: string;
  category: string;
  sub_project: string;
  status?: "open" | "in_progress" | "done" | null;
  due_date?: string | null;
  new_category?: string | null;
  new_sub_project?: string | null;
}

export interface TaskCategory {
  category: string;
  sub_projects: { name: string; count: number }[];
  total: number;
}

export interface Entity {
  text: string;
  entity_type: string;
  confidence: number;
}

export interface DateMention {
  text: string;
  normalized_date: string | null;
  date_type: string;
  confidence: number;
}

export interface ActionItem {
  text: string;
  confidence: number;
  priority: string | null;
}

export interface NoteMetadata {
  note_path: string;
  summary: string;
  key_phrases: string[];
  entities: Entity[];
  dates: DateMention[];
  action_items: ActionItem[];
  extracted_at: string;
  content_hash: string;
  model_used: string;
}

export interface RelatedNote {
  note_path: string;
  note_title: string;
  similarity_score: number;
  shared_entities: string[];
}

export interface LinkSuggestion {
  target_note_path: string;
  target_note_title: string;
  anchor_text: string;
  confidence: number;
  reason: string;
}

export interface TagSuggestion {
  tag: string;
  confidence: number;
  source_notes: string[];
}

export interface NoteSuggestions {
  note_path: string;
  note_title: string;
  related_notes: RelatedNote[];
  suggested_links: LinkSuggestion[];
  suggested_tags: TagSuggestion[];
  generated_at: string;
}

export interface EntityWithSource {
  text: string;
  entity_type: string;
  confidence: number;
  note_path: string;
}

export interface ActionItemWithSource {
  text: string;
  confidence: number;
  priority: string | null;
  note_path: string;
}

export interface IndexStats {
  vector_count: number;
  lexical_count: number;
}

// --- Morning Briefing ---

export interface BriefingTask {
  text: string;
  category: string;
  sub_project: string;
  due_date: string;
  days_open: number;
  first_date: string;
}

export interface DailyContext {
  date: string;
  focus_items: string[];
  notes_items: string[];
}

export interface BriefingResponse {
  today: string;
  today_display: string;
  overdue_tasks: BriefingTask[];
  due_today_tasks: BriefingTask[];
  aging_followups: BriefingTask[];
  yesterday_context: DailyContext | null;
  today_context: DailyContext | null;
  today_events: CalendarEvent[];
  total_open: number;
  feed_counts: Record<string, number>;
}

// --- Feed (FEED-1 attention router) ---

export type FeedVote = "up" | "down";
export type FeedSaveState = "saved" | "failed" | "pending" | "none";

/** Why an item ranked where it did: score = trust × (1 + Σ weight) × recency. */
export interface FeedWhy {
  trust: number;
  keywords: { keyword: string; weight: number }[];
  recency: number;
  score: number;
}

export interface FeedItem {
  id: number;
  url: string;
  source_label: string;
  type: string;
  title: string;
  snippet: string;
  summary: string | null;
  score: number;
  published_at: string | null;
  vote: FeedVote | null;
  save_state: FeedSaveState;
  /** Vault-relative, e.g. "Wiki/x.md", once saved. */
  wiki_path: string | null;
  save_error: string | null;
  /** Null for rows ranked before FEED-2, or unreadable. */
  why: FeedWhy | null;
}

export interface FeedSectionItem {
  url: string;
  title: string;
  take: string;
}

export interface FeedSection {
  heading: string;
  items: FeedSectionItem[];
  /** The section's throughline. Null when the LLM pass fell back to headlines. */
  overview: string | null;
}

export interface FeedResponse {
  generated: boolean;
  sections: FeedSection[];
  items: FeedItem[];
}

// --- Admin / Cost Tracking ---

export interface UsageCostBreakdown {
  cost: number;
  calls: number;
  input_tokens: number;
  output_tokens: number;
}

export interface CostSummaryResponse {
  total_cost: number;
  total_calls: number;
  by_provider: Record<string, UsageCostBreakdown>;
  by_usage_type: Record<string, UsageCostBreakdown>;
  period: string;
}

export interface DailyCost {
  date: string;
  cost_usd: number;
  calls: number;
  by_provider: Record<string, number>;
}

export interface DailyCostsResponse {
  days: number;
  daily: DailyCost[];
}

export interface AnomalyAlert {
  type: string;
  severity: "critical" | "warning" | "info";
  message: string;
  details: Record<string, unknown>;
}

export interface AdminStatsResponse {
  total_queries: number;
  avg_latency_ms: number;
  total_conversations: number;
  index_file_count: number;
  total_llm_calls: number;
  total_llm_cost: number;
  today_cost: number;
  today_calls: number;
  cost_alert: string | null;
  anomalies: AnomalyAlert[];
}

export interface TraceEntry {
  id: number;
  timestamp: string;
  provider: string;
  model: string;
  usage_type: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  trace_id: string | null;
  latency_ms: number | null;
  status: "ok" | "error" | "fallback" | "timeout";
  error_message: string | null;
}

// --- Calendar Events ---

export interface CalendarEvent {
  title: string;
  date: string; // YYYY-MM-DD
  time: string; // "10:30" or ""
  end_date: string; // "2026-02-24" or ""
  source_file: string;
}

// --- Quick Capture ---

export interface CaptureConnection {
  note_path: string;
  note_title: string;
  snippet: string;
  score: number;
}

export interface CaptureResponse {
  filename: string;
  message: string;
  connections: CaptureConnection[];
}

// --- Knowledge Library (Wiki) ---

export interface WikiIngestResponse {
  job_id: string;
  status: string;
  message: string;
}

export interface WikiJobStatusResponse {
  job_id: string;
  status: string;
  error: string;
  result_title: string;
  result_path: string;
}

export interface WikiSaveResponse {
  title: string;
  path: string;
  message: string;
}

export interface WikiSuggestion {
  eligible: boolean;
  reason: string;
}
