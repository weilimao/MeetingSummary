import type { AudioChannelsConfig } from "./config";

export type AudioChannel = "local_mic" | "remote_loopback";

export type MeetingStatus = "running" | "stopping" | "ended";

export type SummaryKind = "final" | "incremental";

export type SummaryViewMode = "rendered" | "raw";

export type DetailLevel = "compact" | "standard" | "detailed" | "exhaustive";

export interface MeetingSession {
  meeting_id: string;
  title: string;
  status: MeetingStatus;
  started_at: string;
  ended_at?: string | null;
  external_meeting_code?: string | null;
}

export interface MeetingListItem extends MeetingSession {
  is_actually_running: boolean;
  turn_count: number;
  incremental_summary_count: number;
  final_summary_count: number;
  has_incremental_summary: boolean;
  has_final_summary: boolean;
}

export interface TranscriptTurn {
  turn_id: string;
  meeting_id: string;
  channel: AudioChannel;
  speaker_id: string;
  speaker_name: string;
  speaker_role: string;
  text: string;
  start_ms: number;
  end_ms: number;
  created_at?: string;
  has_audio?: boolean;
}

export interface SpeakerProfile {
  speaker_id: string;
  display_name: string;
  role: string;
  is_local_user?: boolean;
  is_registered?: boolean;
  sample_count?: number;
}

export interface MeetingSummary {
  meeting_id: string;
  is_incremental: boolean;
  content_markdown: string;
  model_used: string;
  provider_used?: string;
  turn_count_covered: number;
  created_at?: string;
}

export interface AudioDevicesInfo {
  local_mic?: string;
  remote_loopback?: string;
  remote_loopback_standby?: string;
}

export interface ActiveMeetingResponse {
  active: MeetingSession | null;
  speakers: SpeakerProfile[];
  audio_devices: AudioDevicesInfo;
  audio_channels?: AudioChannelsConfig;
}

export interface MeetingDetailResponse {
  meeting: MeetingSession;
  is_actually_running: boolean;
  turns: TranscriptTurn[];
  summaries: MeetingSummary[];
  latest_final_summary: MeetingSummary | null;
  latest_incremental_summary: MeetingSummary | null;
}

export interface StartMeetingResponse {
  meeting: MeetingSession;
  audio_devices: AudioDevicesInfo;
  audio_channels?: AudioChannelsConfig;
}

export interface StopMeetingResponse {
  meeting: MeetingSession;
  saved: boolean;
  turn_count: number;
  incremental_summary_count: number;
  final_summary_count: number;
  archive_path?: string | null;
  auto_naming_scheduled?: boolean;
}

export interface SaveNotice {
  message: string;
}

export interface SaveBannerInfo {
  meetingId: string;
  title: string;
  turnCount: number;
  incCount: number;
  finCount: number;
  autoNaming?: boolean;
}

export type MergedSourceKind = "final" | "incremental" | "transcript";

export type PreferSummaryKind = "auto" | "prefer_incremental" | "final" | "incremental";

export type SingleQaSourceKind = "turns" | "final" | "incremental";

export type QaMode = "single" | "followup";

export interface QaHistoryMessage {
  role: "user" | "assistant";
  content: string;
}

export interface QaConversationTurn {
  id: string;
  question: string;
  answer: string;
  status: "streaming" | "done" | "error";
  sourceLabel?: string;
  scopeKey?: string;
}

export interface MergedSummarySource {
  meeting_id: string;
  title: string;
  started_at: string;
  ended_at?: string | null;
  summary_kind: MergedSourceKind;
  summary_label: string;
  available_kinds?: MergedSourceKind[];
  char_count: number;
}

export interface MergedSummaryPreviewResponse {
  merged_markdown: string;
  sources: MergedSummarySource[];
  skipped: Array<{ meeting_id: string; title: string; reason: string }>;
  truncated: boolean;
}

export interface ImportedMeetingItem {
  meeting_id: string;
  title: string;
  turn_count: number;
  has_final_summary: boolean;
  has_incremental_summary: boolean;
}

export interface ImportMeetingsResponse {
  ok: boolean;
  imported: ImportedMeetingItem[];
  errors: Array<{ filename: string; error: string }>;
}
