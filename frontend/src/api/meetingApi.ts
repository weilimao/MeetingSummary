import { apiJson } from "./httpClient";
import type {
  ActiveMeetingResponse,
  DetailLevel,
  ImportMeetingsResponse,
  MeetingDetailResponse,
  MeetingListItem,
  MeetingSession,
  MeetingSummary,
  StartMeetingResponse,
  StopMeetingResponse,
} from "../types/meeting";
import type { SpeakerRenamedPayload } from "../types/events";

export const meetingApi = {
  getActive(): Promise<ActiveMeetingResponse> {
    return apiJson<ActiveMeetingResponse>("/api/meetings/active");
  },

  list(limit = 30): Promise<{ meetings: MeetingListItem[] }> {
    return apiJson<{ meetings: MeetingListItem[] }>(`/api/meetings?limit=${limit}`);
  },

  getDetail(meetingId: string): Promise<MeetingDetailResponse> {
    return apiJson<MeetingDetailResponse>(`/api/meetings/${encodeURIComponent(meetingId)}`);
  },

  start(title: string): Promise<StartMeetingResponse> {
    return apiJson<StartMeetingResponse>("/api/meetings/start", {
      method: "POST",
      body: JSON.stringify({ title }),
    });
  },

  stop(payload: { title?: string; meeting_id?: string | null }): Promise<StopMeetingResponse> {
    return apiJson<StopMeetingResponse>("/api/meetings/stop", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateTitle(meetingId: string, title: string): Promise<{ meeting: MeetingSession }> {
    return apiJson<{ meeting: MeetingSession }>(`/api/meetings/${encodeURIComponent(meetingId)}/title`, {
      method: "PUT",
      body: JSON.stringify({ title }),
    });
  },

  deleteMeeting(
    meetingId: string,
  ): Promise<{ ok: boolean; meeting_id: string; deleted_archives: number }> {
    return apiJson<{ ok: boolean; meeting_id: string; deleted_archives: number }>(
      `/api/meetings/${encodeURIComponent(meetingId)}`,
      { method: "DELETE" },
    );
  },

  renameSpeaker(
    meetingId: string,
    payload: {
      speaker_id: string;
      display_name: string;
      role: string;
      persist_voiceprint: boolean;
    },
  ): Promise<SpeakerRenamedPayload> {
    return apiJson<SpeakerRenamedPayload>(`/api/meetings/${encodeURIComponent(meetingId)}/speakers/rename`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  summarizeIncremental(
    meetingId: string,
    detailLevel: DetailLevel,
  ): Promise<{ summary: MeetingSummary }> {
    return apiJson<{ summary: MeetingSummary }>(`/api/meetings/${encodeURIComponent(meetingId)}/summarize`, {
      method: "POST",
      body: JSON.stringify({ incremental: true, detail_level: detailLevel }),
    });
  },

  importMeetings(
    files: Array<{ filename: string; content: string }>,
  ): Promise<ImportMeetingsResponse> {
    return apiJson<ImportMeetingsResponse>("/api/meetings/import", {
      method: "POST",
      body: JSON.stringify({ files }),
    });
  },
};
