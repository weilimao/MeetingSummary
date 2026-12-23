import type {
  AppConfigPayload,
  ASRProviderName,
  AudioDevicePreferences,
  AudioDevicesListResponse,
  DownloadProgressInfo,
  LLMProviderName,
  RegisteredVoiceprint,
  RuntimeMode,
  StorageLocationUpdateResult,
  VoiceprintEnrollResult,
} from "../../types/config";
import type { TurnAudioStorageController } from "../../hooks/useTurnAudioStorage";
import type { AudioDevicesInfo, DetailLevel } from "../../types/meeting";
import { AudioDeviceCard } from "./AudioDeviceCard";
import { HardwareAsrCard } from "./HardwareAsrCard";
import { LlmSettingsCard } from "./LlmSettingsCard";
import { StorageLocationCard } from "./StorageLocationCard";
import { VoiceprintCard } from "./VoiceprintCard";

interface SettingsPanelProps {
  config: AppConfigPayload | null;
  voiceprints: RegisteredVoiceprint[];
  summaryDetailLevel: DetailLevel;
  modelsStatusNote: string;
  modelDownloading: boolean;
  modelProgress?: DownloadProgressInfo | null;
  gpuModelsStatusNote?: string;
  gpuModelDownloading?: boolean;
  gpuModelProgress?: DownloadProgressInfo | null;
  onSaveLlm: (payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
    model: string;
    max_tokens: number;
    summary_detail_level: DetailLevel;
  }) => Promise<void>;
  onSaveIncrementalSettings?: (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => Promise<unknown>;
  onTestLlm: () => Promise<{ ok: boolean; provider: string; model: string; reply: string }>;
  onFetchLlmModels?: (payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
  }) => Promise<{ ok: boolean; provider: string; models: string[]; count: number }>;
  onRevealLlmKey: (profileName: string) => Promise<{ profile_name: string; api_key: string }>;
  onSwitchRuntimeMode: (mode: RuntimeMode) => Promise<boolean | void>;
  onUpdatePowerThreads: (threads: number) => Promise<void>;
  onDownloadModels: () => Promise<void>;
  onDownloadGpuModels?: () => Promise<void>;
  onOpenGpuSetup?: () => void;
  onSaveAsr: (payload: {
    provider: ASRProviderName;
    device: string;
    language: string;
    enable_speech_gate: boolean;
    hotwords: string;
  }) => Promise<void>;
  onUpdateSpeakerSettings: (payload: {
    local_multi_speaker: boolean;
    enable_speaker_split: boolean;
    cluster_match_threshold: number;
    registry_match_threshold?: number;
  }) => Promise<void>;
  onEnrollVoiceprint: (
    name: string,
    role: string,
    durationSeconds?: number,
  ) => Promise<VoiceprintEnrollResult>;
  onImportVoiceprint?: (
    name: string,
    role: string,
    file: File,
  ) => Promise<VoiceprintEnrollResult>;
  onDeleteVoiceprint: (speakerId: string) => Promise<void>;
  onUpdateStorageLocation?: (payload: {
    data_dir: string;
    migrate_existing: boolean;
    reset_to_default?: boolean;
  }) => Promise<StorageLocationUpdateResult>;
  onStorageChanged?: (res: StorageLocationUpdateResult) => Promise<void> | void;
  turnAudioStorage?: TurnAudioStorageController;
  onNotifySuccess?: (msg: string) => void;
  audioDevicesInfo?: AudioDevicesListResponse | null;
  audioDevicesLoading?: boolean;
  liveAudioDevices?: AudioDevicesInfo;
  onRefreshAudioDevices?: () => Promise<AudioDevicesListResponse>;
  onSaveAudioDevicePreferences?: (patch: Partial<AudioDevicePreferences>) => Promise<void>;
}

export function SettingsPanel(props: SettingsPanelProps) {
  return (
    <div className="page-scroll-container">
      <div className="settings-page">
        <div className="settings-columns">
          <div className="settings-column">
            <LlmSettingsCard
              config={props.config}
              summaryDetailLevel={props.summaryDetailLevel}
              onSaveLlm={props.onSaveLlm}
              onSaveIncrementalSettings={props.onSaveIncrementalSettings}
              onTestLlm={props.onTestLlm}
              onFetchModels={props.onFetchLlmModels}
              onRevealLlmKey={props.onRevealLlmKey}
            />

            <VoiceprintCard
              config={props.config}
              voiceprints={props.voiceprints}
              onUpdateSpeakerSettings={props.onUpdateSpeakerSettings}
              onEnrollVoiceprint={props.onEnrollVoiceprint}
              onImportVoiceprint={props.onImportVoiceprint}
              onDeleteVoiceprint={props.onDeleteVoiceprint}
            />
          </div>

          <div className="settings-column">
            <HardwareAsrCard
              config={props.config}
              modelsStatusNote={props.modelsStatusNote}
              modelDownloading={props.modelDownloading}
              modelProgress={props.modelProgress}
              gpuModelsStatusNote={props.gpuModelsStatusNote}
              gpuModelDownloading={props.gpuModelDownloading}
              gpuModelProgress={props.gpuModelProgress}
              onSwitchRuntimeMode={props.onSwitchRuntimeMode}
              onUpdatePowerThreads={props.onUpdatePowerThreads}
              onDownloadModels={props.onDownloadModels}
              onDownloadGpuModels={props.onDownloadGpuModels}
              onOpenGpuSetup={props.onOpenGpuSetup}
              onSaveAsr={props.onSaveAsr}
            />

            {props.onRefreshAudioDevices && props.onSaveAudioDevicePreferences && (
              <AudioDeviceCard
                config={props.config}
                devicesInfo={props.audioDevicesInfo || null}
                loading={props.audioDevicesLoading}
                liveAudioDevices={props.liveAudioDevices}
                onRefreshDevices={props.onRefreshAudioDevices}
                onSavePreferences={props.onSaveAudioDevicePreferences}
              />
            )}

            {props.onUpdateStorageLocation && (
              <StorageLocationCard
                config={props.config}
                onUpdateStorageLocation={props.onUpdateStorageLocation}
                onStorageChanged={props.onStorageChanged}
                turnAudioStorage={props.turnAudioStorage}
                onNotifySuccess={props.onNotifySuccess}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
