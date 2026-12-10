import { apiJson } from "./httpClient";
import { streamSseEvents } from "./sseClient";
import type { QuickAnswerRoleConfig } from "../types/config";
import type { QaStreamEvent } from "../types/events";
import type { AudioDevicesInfo, SingleQaSourceKind } from "../types/meeting";

export type QuickAnswerStyle = "concise" | "detailed";

export interface QuickAnswerStatusResponse {
  listening: boolean;
  mode?: string | null;
  audio_devices?: AudioDevicesInfo;
}

export const quickAnswerApi = {
  getStatus(): Promise<QuickAnswerStatusResponse> {
    return apiJson<QuickAnswerStatusResponse>("/api/quick-answer/status");
  },

  startListening(): Promise<QuickAnswerStatusResponse> {
    return apiJson<QuickAnswerStatusResponse>("/api/quick-answer/start", {
      method: "POST",
    });
  },

  stopListening(): Promise<QuickAnswerStatusResponse> {
    return apiJson<QuickAnswerStatusResponse>("/api/quick-answer/stop", {
      method: "POST",
    });
  },

  updateConfig(
    payload: QuickAnswerRoleConfig,
  ): Promise<{ ok: boolean; role_name: string; role_prompt: string }> {
    return apiJson("/api/quick-answer/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  streamAnswer(
    payload: {
      question: string;
      meeting_id?: string | null;
      include_meeting_context: boolean;
      source_kind: SingleQaSourceKind;
      response_style: QuickAnswerStyle;
      role_name?: string;
      role_prompt?: string;
    },
    onEvent: (evt: QaStreamEvent) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    return streamSseEvents<QaStreamEvent>("/api/quick-answer/stream", payload, onEvent, signal);
  },
};
