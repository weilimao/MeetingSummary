import type { DetailLevel } from "./meeting";

export type RuntimeMode = "light_cpu" | "gpu_large";

export type LLMProviderName = "openai" | "anthropic";

export type ASRProviderName = "sherpa_onnx" | "funasr" | "openai";

export interface HardwareCapabilities {
  platform?: string;
  cuda_supported?: boolean;
  sherpa_onnx_installed: boolean;
  funasr_installed: boolean;
  modelscope_installed?: boolean;
  torch_installed: boolean;
  cuda_available: boolean;
  gpu_name: string | null;
  nvidia_gpu_detected?: boolean;
  hardware_gpu_name?: string | null;
  gpu_large_ready: boolean;
  is_frozen?: boolean;
}

export type DownloadPhase =
  | "idle"
  | "preparing"
  | "downloading"
  | "extracting"
  | "verifying"
  | "completed"
  | "failed";

export interface DownloadProgressInfo {
  active: boolean;
  phase: DownloadPhase;
  stage_message: string;
  current_file: string;
  completed_items: number;
  total_items: number;
  downloaded_bytes: number;
  total_bytes: number | null;
  percent: number | null;
  speed_bps: number;
  eta_seconds: number | null;
}

export interface LocalModelsStatus {
  asr_ready: boolean;
  speaker_ready: boolean;
  vad_ready: boolean;
  downloading?: boolean;
  last_error?: string | null;
  progress?: DownloadProgressInfo | null;
}

export interface GpuModelsStatus {
  asr_ready: boolean;
  punc_ready: boolean;
  speaker_ready: boolean;
  all_ready: boolean;
  cache_dir: string;
  downloading?: boolean;
  last_error?: string | null;
  stage_message?: string;
  progress?: DownloadProgressInfo | null;
}

export interface GpuSetupInfo {
  python_exe: string;
  project_root: string;
  commands_cn: string[];
  commands_official: string[];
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

export interface AudioDevicePreferences {
  mic_device_name: string;
  loopback_device_name: string;
}

export interface AudioDeviceEntry {
  index: number;
  name: string;
  channels: number;
  sample_rate: number;
  is_loopback: boolean;
}

export interface AudioDefaultEndpointRef {
  endpoint_id: string;
  name: string;
}

export interface AudioDefaultEndpoints {
  console_output: AudioDefaultEndpointRef | null;
  comm_output: AudioDefaultEndpointRef | null;
  console_input: AudioDefaultEndpointRef | null;
  comm_input: AudioDefaultEndpointRef | null;
}

export interface AudioDevicesListResponse {
  platform?: string;
  devices: AudioDeviceEntry[];
  defaults?: AudioDefaultEndpoints | null;
  selected?: AudioDevicePreferences;
  active_devices?: {
    local_mic?: string;
    remote_loopback?: string;
    remote_loopback_standby?: string;
  };
  error?: string;
}

export interface QuickAnswerRoleConfig {
  role_name: string;
  role_prompt: string;
}

export interface StorageLocationInfo {
  data_dir: string;
  default_data_dir: string;
  is_custom: boolean;
  db_path: string;
  export_dir: string;
  models_dir: string;
}

export interface StorageLocationUpdateResult {
  ok: boolean;
  data_dir: string;
  default_data_dir: string;
  is_custom: boolean;
  migrated_existing: boolean;
  copied_files: number;
  copied_bytes: number;
  source_dir: string;
}

export interface AppConfigPayload {
  runtime_mode: RuntimeMode;
  capabilities: HardwareCapabilities;
  models: LocalModelsStatus;
  gpu_models?: GpuModelsStatus;
  gpu_setup?: GpuSetupInfo;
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
    enable_incremental_summary?: boolean;
    summary_interval_seconds: number;
    summary_min_new_turns?: number;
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
  audio_device_preferences?: AudioDevicePreferences;
  quick_answer?: QuickAnswerRoleConfig;
  storage?: StorageLocationInfo;
}

export interface RegisteredVoiceprint {
  speaker_id: string;
  display_name: string;
  role: string;
  sample_count: number;
}

export interface VoiceprintEnrollResult {
  ok: boolean;
  voiceprint: RegisteredVoiceprint;
  voiced_ms?: number;
}

export interface McpToolSummary {
  name: string;
  description: string;
}

export interface McpResourceSummary {
  uri: string;
  name: string;
  description: string;
  mimeType: string;
}

export interface McpConnectionInfo {
  enabled: boolean;
  endpoint_path: string;
  http_url: string;
  auth_required: boolean;
  stdio_command: string;
  stdio_args: string[];
  project_root: string;
  tools: McpToolSummary[];
  resources: McpResourceSummary[];
}
