export type Metrics = {
  ingestion: { status: string; count: number }[];
  evaluations: {
    total: number; average_score: number | null; needs_review: number;
    converted: number; pass_rate?: number | null;
  };
};

export type Call = {
  evaluation_id: number; call_uuid: string; call_group_id?: string;
  agent_name?: string; lead_phone?: string; call_date?: string;
  duration_seconds?: number; detected_loan_type?: string; category?: string;
  qa_score?: number | null; review_status: string; call_timestamp: string;
  qa_outcome?: string; non_gradable_reason?: string; manual_review_required?: number;
  calibration_program?: string; overall_status?: string; pass_rate_credit?: number | null;
};

export type Recording = {
  ingestion_id: number; record_id?: string; filename: string;
  call_started_at?: string; call_ended_at?: string; segment_order?: number;
  transcription_provider?: string; transcription_model?: string;
  transcription_segments_json?: string; transcription_language?: string;
  transcription_fallback_used?: number;
};

export type Evaluation = Call & {
  transcription_text?: string; qa_feedback?: string; qa_summary?: string;
  grading_json?: string; reviewed_by?: string; reviewed_at?: string;
  rubric_version?: string; model_name?: string; recordings: Recording[];
};

export type CalibrationCriterion = {
  criterion_id?: string; key?: string; description?: string; name?: string;
  status?: string; evidence?: string; timestamp?: string; rationale?: string;
  program_rule?: string; severity?: string;
};

export type ShadowItem = {
  call_group_id: string; primary_program: string; program_confidence: number;
  classification_status: string; qa_outcome?: string; non_gradable_reason?: string;
  hangup_party?: string; call_end_reason?: string; manual_review_required?: number;
  shadow_score?: number; official_score?: number; updated_at: string;
};
