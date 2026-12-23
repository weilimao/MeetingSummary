import { apiJson } from "./httpClient";
import type {
  AppConfigPayload,
  ASRProviderName,
  AudioBitratePreset,
  AudioChannelsConfig,
  AudioDevicePreferences,
  AudioDevicesListResponse,
  DownloadProgressInfo,
  GpuModelsStatus,
  GpuRuntimeStatus,
  LLMProviderName,
  LocalModelsStatus,
  McpConnectionInfo,
  RegisteredVoiceprint,
  RuntimeMode,
  StorageLocationUpdateResult,
  TurnAudioCleanupResult,
  TurnAudioStoragePayload,
  VoiceprintEnrollResult,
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

  fetchLlmModels(payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
  }): Promise<{ ok: boolean; provider: string; models: string[]; count: number }> {
    return apiJson("/api/config/llm/models", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  revealLlmKey(profileName: string): Promise<{ profile_name: string; api_key: string }> {
    return apiJson(`/api/config/llm/${encodeURIComponent(profileName)}/key`);
  },

  updateSummaryConfig(payload: {
    summary_detail_level?: DetailLevel;
    enable_incremental_summary?: boolean;
    summary_interval_seconds?: number;
    summary_min_new_turns?: number;
  }): Promise<{
    ok: boolean;
    summary_detail_level: DetailLevel;
    enable_incremental_summary: boolean;
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }> {
    return apiJson("/api/config/summary", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  updateSummaryDetail(level: DetailLevel): Promise<{
    ok: boolean;
    summary_detail_level: DetailLevel;
    enable_incremental_summary?: boolean;
    summary_interval_seconds?: number;
    summary_min_new_turns?: number;
  }> {
    return configApi.updateSummaryConfig({ summary_detail_level: level });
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
    registry_match_threshold?: number;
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

  getAudioDevices(): Promise<AudioDevicesListResponse> {
    return apiJson<AudioDevicesListResponse>("/api/config/audio-devices");
  },

  updateAudioChannels(
    payload: Partial<AudioChannelsConfig & AudioDevicePreferences>,
  ): Promise<{
    ok: boolean;
    enable_mic: boolean;
    enable_loopback: boolean;
    mic_device_name?: string;
    loopback_device_name?: string;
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

  downloadModels(): Promise<{
    started: boolean;
    downloading: boolean;
    message: string;
    progress?: DownloadProgressInfo | null;
  }> {
    return apiJson("/api/config/models/download", { method: "POST" });
  },

  getGpuModelsStatus(): Promise<GpuModelsStatus> {
    return apiJson("/api/config/gpu/models/status");
  },

  downloadGpuModels(): Promise<{
    started: boolean;
    downloading: boolean;
    message: string;
    progress?: DownloadProgressInfo | null;
  }> {
    return apiJson("/api/config/gpu/models/download", { method: "POST" });
  },

  getGpuInstallScriptUrl(mirror: "cn" | "official" = "cn", downloadModels = true): string {
    return `/api/config/gpu/install-script?mirror=${encodeURIComponent(mirror)}&download_models=${
      downloadModels ? "true" : "false"
    }`;
  },

  getGpuRuntimeStatus(): Promise<GpuRuntimeStatus> {
    return apiJson<GpuRuntimeStatus>("/api/config/gpu/runtime/status");
  },

  updateGpuRuntimeLocation(payload: {
    runtime_dir: string;
    reset_to_default?: boolean;
  }): Promise<GpuRuntimeStatus & { ok: boolean }> {
    return apiJson("/api/config/gpu/runtime/location", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  installGpuRuntime(payload: {
    mirror: "cn" | "official";
    download_models: boolean;
    runtime_dir?: string;
  }): Promise<{
    started: boolean;
    installing: boolean;
    runtime_dir?: string;
    message: string;
    progress?: DownloadProgressInfo | null;
  }> {
    return apiJson("/api/config/gpu/runtime/install", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  cancelGpuRuntimeInstall(): Promise<{ ok: boolean; cancelled: boolean; installing: boolean }> {
    return apiJson("/api/config/gpu/runtime/cancel", { method: "POST" });
  },

  uninstallGpuRuntime(): Promise<{
    ok: boolean;
    removed: boolean;
    runtime_dir: string;
    switched_to_cpu: boolean;
  }> {
    return apiJson("/api/config/gpu/runtime", { method: "DELETE" });
  },

  listVoiceprints(): Promise<{ voiceprints: RegisteredVoiceprint[] }> {
    return apiJson("/api/config/voiceprints");
  },

  enrollVoiceprint(payload: {
    display_name: string;
    role: string;
    duration_seconds: number;
  }): Promise<VoiceprintEnrollResult> {
    return apiJson("/api/config/voiceprints/enroll", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  importVoiceprint(payload: {
    display_name: string;
    role: string;
    filename: string;
    audio_base64: string;
  }): Promise<VoiceprintEnrollResult> {
    return apiJson("/api/config/voiceprints/import", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteVoiceprint(speakerId: string): Promise<{ ok: boolean }> {
    return apiJson(`/api/config/voiceprints/${encodeURIComponent(speakerId)}`, {
      method: "DELETE",
    });
  },

  getMcpInfo(): Promise<McpConnectionInfo> {
    return apiJson<McpConnectionInfo>("/api/config/mcp");
  },

  browseStorageDirectory(initialDir = ""): Promise<{ cancelled: boolean; path: string }> {
    return apiJson("/api/config/storage/browse", {
      method: "POST",
      body: JSON.stringify({ initial_dir: initialDir }),
    });
  },

  updateStorageLocation(payload: {
    data_dir: string;
    migrate_existing: boolean;
    reset_to_default?: boolean;
  }): Promise<StorageLocationUpdateResult> {
    return apiJson<StorageLocationUpdateResult>("/api/config/storage", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  getTurnAudioStorage(): Promise<TurnAudioStoragePayload> {
    return apiJson<TurnAudioStoragePayload>("/api/storage/audio");
  },

  updateTurnAudioStorage(payload: {
    enable_turn_audio?: boolean;
    audio_bitrate_preset?: AudioBitratePreset;
    audio_retention_days?: number;
  }): Promise<TurnAudioStoragePayload> {
    return apiJson<TurnAudioStoragePayload>("/api/storage/audio", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  cleanupTurnAudioStorage(payload: {
    older_than_days?: number;
    delete_all?: boolean;
  }): Promise<TurnAudioCleanupResult> {
    return apiJson<TurnAudioCleanupResult>("/api/storage/audio/cleanup", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
};
