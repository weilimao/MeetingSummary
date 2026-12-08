import type { DetailLevel } from "./meeting";

export type RuntimeMode = "light_cpu" | "gpu_large";

export type LLMProviderName = "openai" | "anthropic";

export type ASRProviderName = "sherpa_onnx" | "funasr" | "openai";

export interface HardwareCapabilities {
  sherpa_onnx_installed: boolean;
  funasr_installed: boolean;
  torch_installed: boolean;
  cuda_available: boolean;
  gpu_name: string | null;
  gpu_large_ready: boolean;
}

export interface LocalModelsStatus {
  asr_ready: boolean;
  speaker_ready: boolean;
  vad_ready: boolean;
  downloading?: boolean;
  last_error?: string | null;
}

export interface LanguagePreset {
  code: string;
  label: string;
  mode: "mixed" | "single";
}

export interface DetailLevelPreset {
  code: DetailLevel;
  label: string;
}

export interface LLMProfileView {
  provider: LLMProviderName;
  base_url: string;
  model: string;
  temperature: number;
  max_tokens: number;
  has_api_key: boolean;
  api_key_masked: string;
}

export interface AudioChannelsConfig {
  enable_mic: boolean;
  enable_loopback: boolean;
}

export interface AppConfigPayload {
  runtime_mode: RuntimeMode;
  capabilities: HardwareCapabilities;
  models: LocalModelsStatus;
  asr: {
    provider: ASRProviderName;
    device: string;
    language: string;
    language_presets: LanguagePreset[];
    enable_speech_gate: boolean;
    silero_vad_threshold: number;
    sherpa_num_threads: number;
    funasr_model: string;
    hotwords: string;
    openai_base_url: string;
    openai_model: string;
    has_openai_api_key: boolean;
  };
  llm: {
    active_profile: string;
    summary_interval_seconds: number;
    summary_detail_level: DetailLevel;
    detail_level_presets: DetailLevelPreset[];
    profiles: Record<string, LLMProfileView>;
  };
  speaker: {
    enabled: boolean;
    local_multi_speaker: boolean;
    cluster_match_threshold: number;
    enable_speaker_split: boolean;
    sherpa_num_threads: number;
    max_embedding_duration_ms: number;
    local_user_name: string;
    local_user_role: string;
    registry_match_threshold: number;
  };
  audio?: AudioChannelsConfig;
}

export interface RegisteredVoiceprint {
  speaker_id: string;
  display_name: string;
  role: string;
  sample_count: number;
}
