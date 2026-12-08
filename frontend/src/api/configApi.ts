import { apiJson } from "./httpClient";
import type {
  AppConfigPayload,
  ASRProviderName,
  AudioChannelsConfig,
  LLMProviderName,
  LocalModelsStatus,
  RegisteredVoiceprint,
  RuntimeMode,
} from "../types/config";
import type { AudioDevicesInfo, DetailLevel } from "../types/meeting";

export const configApi = {
  getConfig(): Promise<AppConfigPayload> {
    return apiJson<AppConfigPayload>("/api/config");
  },

  updateLlm(payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
    model: string;
    max_tokens: number;
    summary_detail_level: DetailLevel;
    set_active: boolean;
  }): Promise<{ ok: boolean; active_profile: string; summary_detail_level: DetailLevel }> {
    return apiJson("/api/config/llm", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  testLlm(): Promise<{ ok: boolean; provider: string; model: string; reply: string }> {
    return apiJson("/api/config/llm/test", { method: "POST" });
  },

  revealLlmKey(profileName: string): Promise<{ profile_name: string; api_key: string }> {
    return apiJson(`/api/config/llm/${encodeURIComponent(profileName)}/key`);
  },

  updateSummaryDetail(level: DetailLevel): Promise<{ ok: boolean; summary_detail_level: DetailLevel }> {
    return apiJson("/api/config/summary", {
      method: "PUT",
      body: JSON.stringify({ summary_detail_level: level }),
    });
  },

  updateAsr(payload: {
    provider?: ASRProviderName;
    device?: string;
    language?: string;
    enable_speech_gate?: boolean;
    hotwords?: string;
  }): Promise<{ ok: boolean; provider: string; language: string; enable_speech_gate: boolean }> {
    return apiJson("/api/config/asr", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  updateSpeaker(payload: {
    local_multi_speaker?: boolean;
    cluster_match_threshold?: number;
    enable_speaker_split?: boolean;
  }): Promise<{ ok: boolean }> {
    return apiJson("/api/config/speaker", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  updatePower(cpuThreads: number): Promise<{ ok: boolean; cpu_threads: number }> {
    return apiJson("/api/config/power", {
      method: "PUT",
      body: JSON.stringify({ cpu_threads: cpuThreads }),
    });
  },

  updateAudioChannels(payload: Partial<AudioChannelsConfig>): Promise<{
    ok: boolean;
    enable_mic: boolean;
    enable_loopback: boolean;
    audio_devices?: AudioDevicesInfo;
  }> {
    return apiJson("/api/config/audio", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  setRuntimeMode(mode: RuntimeMode): Promise<{ ok: boolean; runtime_mode: RuntimeMode }> {
    return apiJson("/api/config/runtime-mode", {
      method: "PUT",
      body: JSON.stringify({ mode }),
    });
  },

  getModelsStatus(): Promise<LocalModelsStatus> {
    return apiJson("/api/config/models/status");
  },

  downloadModels(): Promise<{ started: boolean; downloading: boolean; message: string }> {
    return apiJson("/api/config/models/download", { method: "POST" });
  },

  listVoiceprints(): Promise<{ voiceprints: RegisteredVoiceprint[] }> {
    return apiJson("/api/config/voiceprints");
  },

  enrollVoiceprint(payload: {
    display_name: string;
    role: string;
    duration_seconds: number;
  }): Promise<{ ok: boolean; voiceprint: RegisteredVoiceprint }> {
    return apiJson("/api/config/voiceprints/enroll", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteVoiceprint(speakerId: string): Promise<{ ok: boolean }> {
    return apiJson(`/api/config/voiceprints/${encodeURIComponent(speakerId)}`, {
      method: "DELETE",
    });
  },
};
