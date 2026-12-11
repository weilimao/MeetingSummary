import type { AudioDevicesInfo, MeetingStatus, MeetingSummary, TranscriptTurn } from "./meeting";

export interface SpeakerRenamedPayload {
  meeting_id: string;
  speaker_id: string;
  source_speaker_id?: string;
  merged?: boolean;
  display_name: string;
  role: string;
  is_registered?: boolean;
}

export interface MeetingStatusPayload {
  meeting_id: string;
  status: MeetingStatus;
}

export interface MeetingTitleUpdatedPayload {
  meeting_id: string;
  title: string;
  source?: string;
}

export interface MeetingAutoNamingFinishedPayload {
  meeting_id: string;
  status: "skipped" | "failed" | "updated";
  reason?: string;
}

export interface AudioLevelPayload {
  meeting_id: string;
  local_rms: number;
  remote_rms: number;
  threshold?: number;
}

export interface AudioChannelsPayload {
  meeting_id: string;
  enable_mic: boolean;
  enable_loopback: boolean;
  audio_devices?: AudioDevicesInfo;
}

export interface PipelineErrorPayload {
  meeting_id: string;
  message: string;
}

export interface QuickAnswerStatusPayload {
  listening: boolean;
  mode?: string | null;
  audio_devices?: AudioDevicesInfo;
  error?: string;
}

export interface QuickAnswerLevelPayload {
  remote_rms: number;
  threshold?: number;
}

export interface QuickAnswerTranscriptPayload {
  utterance_id: string;
  text: string;
  start_ms: number;
  end_ms: number;
  duration_ms: number;
  created_at?: string;
}

export type WsDomainEvent =
  | { topic: "transcript.turn"; payload: TranscriptTurn; timestamp?: string }
  | { topic: "speaker.renamed"; payload: SpeakerRenamedPayload; timestamp?: string }
  | { topic: "summary.updated"; payload: MeetingSummary; timestamp?: string }
  | { topic: "meeting.status"; payload: MeetingStatusPayload; timestamp?: string }
  | { topic: "meeting.title_updated"; payload: MeetingTitleUpdatedPayload; timestamp?: string }
  | { topic: "meeting.auto_naming_finished"; payload: MeetingAutoNamingFinishedPayload; timestamp?: string }
  | { topic: "audio.level"; payload: AudioLevelPayload; timestamp?: string }
  | { topic: "audio.channels"; payload: AudioChannelsPayload; timestamp?: string }
  | { topic: "pipeline.error"; payload: PipelineErrorPayload; timestamp?: string }
  | { topic: "quick_answer.status"; payload: QuickAnswerStatusPayload; timestamp?: string }
  | { topic: "quick_answer.level"; payload: QuickAnswerLevelPayload; timestamp?: string }
  | { topic: "quick_answer.transcript"; payload: QuickAnswerTranscriptPayload; timestamp?: string };

export interface SummarizeStreamEvent {
  event: "status" | "section_start" | "delta" | "done" | "error";
  message?: string;
  index?: number;
  total?: number;
  title?: string;
  delta?: string;
  summary?: MeetingSummary;
  error?: string;
}

export interface QaStreamEvent {
  delta?: string;
  done?: boolean;
  error?: string;
}
