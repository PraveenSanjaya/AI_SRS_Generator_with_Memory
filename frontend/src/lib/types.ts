export type Role = "owner" | "editor" | "viewer";

export interface AppConfig {
  auth_mode: string;
  ai_mode: "mock" | "live";
  llm_model: string;
  embedding_model: string;
  github_mode: string;
  env: string;
  max_upload_bytes: number;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  goals: string;
  archived: boolean;
  is_demo: boolean;
  role?: Role;
  source_count: number;
  requirements: Record<string, number>;
  requirement_total: number;
  open_questions: number;
  open_conflicts: number;
  processing_sources: number;
  failed_sources: number;
  latest_srs: { version: number; status: string } | null;
  last_activity: { action: string; at: string } | null;
}

export interface Source {
  id: string;
  title: string;
  kind: string;
  status: "pending" | "processing" | "processed" | "failed" | "no_text";
  status_message: string;
  flags: string[];
  version: number;
  filename: string | null;
  size_bytes: number | null;
}

export interface Evidence {
  chunk_id: string;
  quote: string;
  source_title: string;
  location: string;
}

export interface Requirement {
  id: string;
  display_id: string;
  title: string;
  description: string;
  type: string;
  priority: string;
  status: string;
  origin: string;
  actors: string[];
  acceptance_criteria: string[];
  assumptions: string[];
  revision: number;
  evidence: Evidence[];
  open_conflicts: number;
}

export interface Question {
  id: string;
  question: string;
  why_it_matters: string;
  status: "open" | "answered" | "deferred";
  critical: boolean;
  requirement_display_id: string | null;
  answer: string | null;
}

export interface Decision {
  id: string;
  display_id: string;
  category: string;
  topic: string;
  statement: string;
  provenance: string;
  approval_state: string;
  status: string;
  revision: number;
}

export interface ConflictItem {
  id: string;
  kind: string;
  status: string;
  summary: string;
  left_label: string;
  right_label: string;
  resolution: string;
}

export interface SrsSection {
  key: string;
  title: string;
  content: string;
  manual: boolean;
  regenerated?: string;
}

export interface SrsVersionSummary {
  id: string;
  document_id: string;
  version: number;
  status: string;
  change_note: string;
  override_reason: string;
}

export interface SrsVersion extends SrsVersionSummary {
  sections: SrsSection[];
  generation: { mock_ai?: boolean; llm?: string };
  blockers: string[];
}

export interface IssueDraft {
  requirement_id: string;
  ref: string;
  title: string;
  body: string;
  labels: string[];
  already_created: { number: number; url: string } | null;
}

export interface IssueResult {
  requirement_id: string;
  ref: string;
  status: "created" | "reconciled" | "skipped_existing" | "retry" | "failed";
  number?: number;
  url?: string;
  error?: string;
}
