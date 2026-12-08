import type {
  AppConfigPayload,
  ASRProviderName,
  LLMProviderName,
  RegisteredVoiceprint,
  RuntimeMode,
} from "../../types/config";
import type { DetailLevel } from "../../types/meeting";
import { HardwareAsrCard } from "./HardwareAsrCard";
import { LlmSettingsCard } from "./LlmSettingsCard";
import { VoiceprintCard } from "./VoiceprintCard";

interface SettingsPanelProps {
  config: AppConfigPayload | null;
  voiceprints: RegisteredVoiceprint[];
  summaryDetailLevel: DetailLevel;
  modelsStatusNote: string;
  modelDownloading: boolean;
  onSaveLlm: (payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
    model: string;
    max_tokens: number;
    summary_detail_level: DetailLevel;
  }) => Promise<void>;
  onTestLlm: () => Promise<{ ok: boolean; provider: string; model: string; reply: string }>;
  onRevealLlmKey: (profileName: string) => Promise<{ profile_name: string; api_key: string }>;
  onSwitchRuntimeMode: (mode: RuntimeMode) => Promise<void>;
  onUpdatePowerThreads: (threads: number) => Promise<void>;
  onDownloadModels: () => Promise<void>;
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
  }) => Promise<void>;
  onEnrollVoiceprint: (name: string, role: string) => Promise<{
    voiceprint: RegisteredVoiceprint;
  }>;
  onDeleteVoiceprint: (speakerId: string) => Promise<void>;
}

export function SettingsPanel(props: SettingsPanelProps) {
  return (
    <div className="page-scroll-container">
      <div className="settings-grid">
        <LlmSettingsCard
          config={props.config}
          summaryDetailLevel={props.summaryDetailLevel}
          onSaveLlm={props.onSaveLlm}
          onTestLlm={props.onTestLlm}
          onRevealLlmKey={props.onRevealLlmKey}
        />

        <HardwareAsrCard
          config={props.config}
          modelsStatusNote={props.modelsStatusNote}
          modelDownloading={props.modelDownloading}
          onSwitchRuntimeMode={props.onSwitchRuntimeMode}
          onUpdatePowerThreads={props.onUpdatePowerThreads}
          onDownloadModels={props.onDownloadModels}
          onSaveAsr={props.onSaveAsr}
        />

        <VoiceprintCard
          config={props.config}
          voiceprints={props.voiceprints}
          onUpdateSpeakerSettings={props.onUpdateSpeakerSettings}
          onEnrollVoiceprint={props.onEnrollVoiceprint}
          onDeleteVoiceprint={props.onDeleteVoiceprint}
        />
      </div>
    </div>
  );
}
