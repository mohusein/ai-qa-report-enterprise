export type Call = {
  evaluation_id: number;
  call_uuid: string;
  call_group_id?: string;
  agent_name?: string;
  lead_phone?: string;
  lead_id?: string;
  call_date?: string;
  duration_seconds?: number;
  detected_loan_type?: string;
  calibration_program?: string;
  qa_score?: number | null;
  review_status: string;
  call_timestamp: string;
  overall_status?: string;
  final_result?: string;
  qa_outcome?: string;
  non_gradable_reason?: string;
  vicidial_system?: string;
  source_dialer?: string;
  campaign_id?: string;
  list_id?: string;
  selected_calibration?: string;
  calibration_selection_method?: string;
  calibration_routing_error?: string;
  recording_id?: string;
  disposition?: string;
  transcript_status?: string;
  transcript_length?: number;
  grading_status?: string;
  review_reason?: string;
  processing_error?: string;
  is_gradable?: boolean;
  non_gradable_reason_code?: string;
  non_gradable_reason_detail?: string;
  audio_format?: string;
  audio_duration_seconds?: number;
  audio_validation_status?: string;
  transcript_word_count?: number;
  user_group?: string;
  transfer_status?: string;
  uniqueid?: string;
  source_table?: string;
  client?: string;
  client_names?: string[];
  partners?: Array<{client_name?: string; partner_id?: string; filter_id?: string; filter_title?: string}>;
  program_code?: string;
  payout_code?: string;
};
export type Recording = {
  ingestion_id: number;
  filename: string;
  segment_order?: number;
  transcription_provider?: string;
  transcription_model?: string;
  transcription_status?: string;
  transcript_length?: number;
};
export type Criterion = {
  criterion_id?: string;
  key?: string;
  description?: string;
  name?: string;
  status?: string;
  evidence?: string | EvidenceSegment[];
  timestamp?: string;
  rationale?: string;
  program_rule?: string;
  severity?: string;
};
export type EvidenceSegment = {
  start_seconds: number; end_seconds: number; timestamp: string; speaker: string;
  speaker_id?: string; speaker_role?: string; confidence?: number;
  excerpt: string; ingestion_id?: number; recording_id?: string; seek_seconds?: number;
};
export type Evaluation = Call & {
  qa_feedback?: string;
  qa_summary?: string;
  grading_json?: string;
  reviewed_by?: string;
  reviewed_at?: string;
  rubric_version?: string;
  model_name?: string;
  recordings: Recording[];
  metadata?: Record<string, unknown>;
};
export type TranscriptSegment = {
  ingestion_id: number;
  filename: string;
  speaker_id: string;
  speaker_role: "agent" | "homeowner" | "banker" | "unknown";
  speaker_label: string;
  text?: string;
  content?: string;
  utterance?: string;
  start_seconds: number;
  end_seconds: number;
  confidence?: number;
};
export type Ingestion = {
  ingestion_id: number;
  filename: string;
  source: string;
  status: string;
  attempts: number;
  last_error?: string;
  updated_at: string;
};
export type Metrics = {
  ingestion: { status: string; count: number }[];
  evaluations: {
    total: number;
    average_score: number | null;
    needs_review: number;
    pass_rate: number | null;
  };
};
export type SystemStatus = {
  database: string;
  active: number;
  failed: number;
  stale: number;
  queue: { status: string; count: number }[];
  failures: Ingestion[];
};
export type RegradeJob = {
  job_id?: number; status: string; total_recordings?: number; eligible_recordings?: number;
  progress_percentage?: number; counts: Record<string, number>; grading_version?: string;
};
export type ConnectorHealth = {
  connectors: Record<string, {
    database_status?: string; recording_server_status?: string;
    last_successful_sync?: string; last_attempt?: string;
    observed?: number; downloaded?: number; failed?: number; error?: string;
  }>;
  pending_jobs: number;
  failed_jobs: number;
};
export type MetricPoint = { label: string; count: number };
export type Dashboard = {
  sample_data: boolean;
  summary: {
    total: number;
    pass_rate: number;
    fail_rate: number;
    review_rate: number;
    hangup_count: number;
    hangup_rate: number;
    average_score: number | null;
  };
  over_time: MetricPoint[];
  by_client: MetricPoint[];
  by_campaign: MetricPoint[];
  by_dialer: MetricPoint[];
  by_agent: MetricPoint[];
  by_team: MetricPoint[];
  by_calibration: MetricPoint[];
  calibrations: Array<{
    dialer: string;
    program: string;
    evaluated: number;
    passed: number;
    partial: number;
    failed: number;
    needs_review: number;
  }>;
};
export type FilterOptions = {
  dialers: string[];
  campaigns: string[];
  clients: string[];
  teams: string[];
  agents: string[];
  results: string[];
  agents_by_team: Record<string, string[]>;
};
