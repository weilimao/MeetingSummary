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

export type WsDomainEvent =
  | { topic: "transcript.turn"; payload: TranscriptTurn; timestamp?: string }
  | { topic: "speaker.renamed"; payload: SpeakerRenamedPayload; timestamp?: string }
  | { topic: "summary.updated"; payload: MeetingSummary; timestamp?: string }
  | { topic: "meeting.status"; payload: MeetingStatusPayload; timestamp?: string }
  | { topic: "audio.level"; payload: AudioLevelPayload; timestamp?: string }
  | { topic: "audio.channels"; payload: AudioChannelsPayload; timestamp?: string }
  | { topic: "pipeline.error"; payload: PipelineErrorPayload; timestamp?: string };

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
