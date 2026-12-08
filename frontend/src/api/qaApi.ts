import { apiJson } from "./httpClient";
import type {
  AudioChannel,
  MergedSourceKind,
  MergedSummaryPreviewResponse,
  PreferSummaryKind,
} from "../types/meeting";

export const qaApi = {
  startVoiceQa(channel: AudioChannel = "remote_loopback"): Promise<{
    recording: boolean;
    channel: string;
    mode: string;
  }> {
    return apiJson("/api/qa/voice/start", {
      method: "POST",
      body: JSON.stringify({ channel }),
    });
  },

  stopVoiceQa(): Promise<{
    text: string;
    channel: string;
    duration_ms: number;
    empty_reason?: string;
  }> {
    return apiJson("/api/qa/voice/stop", {
      method: "POST",
    });
  },

  cancelVoiceQa(): Promise<{ ok: boolean }> {
    return apiJson("/api/qa/voice/cancel", {
      method: "POST",
    });
  },

  previewMergedSummaries(
    meetingIds: string[],
    preferKind: PreferSummaryKind = "auto",
    sourceOverrides: Record<string, MergedSourceKind> = {},
  ): Promise<MergedSummaryPreviewResponse> {
    return apiJson<MergedSummaryPreviewResponse>("/api/meetings/merged/preview", {
      method: "POST",
      body: JSON.stringify({
        meeting_ids: meetingIds,
        prefer_kind: preferKind,
        source_overrides: sourceOverrides,
      }),
    });
  },
};
