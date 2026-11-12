export type Service = 'fnol' | 'claims' | 'simulator';
export type Session = {
  mode: 'local' | 'locked' | 'oidc';
  authenticated: boolean;
  reviewer: { id: string; name: string; tenant?: string } | null;
  csrf: string | null;
  loginUrl: string;
  logoutUrl: string;
  services: Record<Service, { enabled: boolean; authenticated: boolean; loginUrl: string }>;
};
export type Listing<T> = { items: T[]; next_after?: string | null };
export type Health = { mode: string; synthetic_only: boolean; simulator_enabled?: boolean; model_mode?: string; mailbox_enabled?: boolean };
export type Citation = { document_id: string; quote: string; start?: number | null; end?: number | null; page?: number | null };
export type Field = { value: string | null; confirmed_by: string | null; evidence: Citation[]; candidates: { value: string; confidence: number; evidence: Citation[] }[] };
export type Case = {
  id: string; version: number; evidence_version: number; status: string; case_type: string;
  fields: Record<string, Field>; issues: { code: string; detail: string; field: string | null }[];
  classification: { confidence: number; evidence: Citation[]; intent: string; multiple_losses: boolean } | null;
  assigned_to: string | null; updated_at: string; active_session: string | null; pending_events: number;
  bundle_path: string | null; documents_confirmed_revision: number | null; policy_confirmed_revision: number | null;
};
export type Document = { document_id: string; filename: string; content_type: string; size: number; problem: string | null; sha256?: string };
export type Message = { message_key: string; subject: string; sender: string; received_at: string; body: string; attachments: Document[] };
export type Run = {
  id: string; caseId: string; state: string; bundle_revision: number; attempts: number;
  event: { snapshot: { claim_id: string; revision: number; facts: Record<string, string> }; evidence_revision: number };
  is_current?: boolean; bundle_path: string | null; error_code: string | null;
};
export type ActionReview = { decision: 'approve' | 'edit' | 'reject'; note: string; edited_title?: string; edited_rationale?: string };
export type Recommendation = { action_id: string; action_type: string; title: string; rationale: string; priority: string; evidence: Citation[] };
export type Bundle = {
  run_id: string; bundle_revision: number; status: string; generated_at: string;
  extracted_facts: { field: string; value: string; evidence: Citation[] }[];
  recommendations: Recommendation[]; limitations: string[];
  assessments: { specialist: string; status: string; summary: string; findings: { statement: string; evidence: Citation[] }[] }[];
  source_documents: { document_id: string; content_type: string; sha256: string; blob_name: string; version_id: string | null }[];
  reviews: Record<string, ActionReview>; reviewed_by: string | null; reviewed_at: string | null; review_note: string | null;
};