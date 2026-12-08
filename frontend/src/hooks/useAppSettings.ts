import { useCallback, useEffect, useRef, useState } from "react";
import { configApi } from "../api/configApi";
import type {
  AppConfigPayload,
  ASRProviderName,
  AudioChannelsConfig,
  LLMProviderName,
  RegisteredVoiceprint,
  RuntimeMode,
} from "../types/config";
import type { DetailLevel } from "../types/meeting";

export function useAppSettings() {
  const [config, setConfig] = useState<AppConfigPayload | null>(null);
  const [voiceprints, setVoiceprints] = useState<RegisteredVoiceprint[]>([]);
  const [modelDownloading, setModelDownloading] = useState(false);
  const [modelAlertOverride, setModelAlertOverride] = useState<string>("");
  const [modelsStatusNote, setModelsStatusNote] = useState<string>("");
  const pollTimerRef = useRef<number | null>(null);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const refreshConfigAndLists = useCallback(async () => {
    const [cfg, vpData] = await Promise.all([
      configApi.getConfig(),
      configApi.listVoiceprints(),
    ]);
    setConfig(cfg);
    setVoiceprints(vpData.voiceprints || []);
    return cfg;
  }, []);

  useEffect(() => {
    refreshConfigAndLists().catch(() => {
      // Initial fetch failure is handled gracefully in UI alerts.
    });
    return () => stopPolling();
  }, [refreshConfigAndLists, stopPolling]);

  const switchRuntimeMode = useCallback(
    async (mode: RuntimeMode) => {
      const res = await configApi.setRuntimeMode(mode);
      await refreshConfigAndLists();
      return res;
    },
    [refreshConfigAndLists],
  );

  const triggerModelDownload = useCallback(async () => {
    const res = await configApi.downloadModels();
    setModelsStatusNote(res.message);
    setModelAlertOverride("正在后台下载离线模型（约 256MB），请稍候...");
    setModelDownloading(true);
    stopPolling();
    pollTimerRef.current = window.setInterval(async () => {
      try {
        const st = await configApi.getModelsStatus();
        if (!st.downloading) {
          stopPolling();
          setModelDownloading(false);
          if (st.last_error) {
            setModelsStatusNote(`下载失败：${st.last_error}`);
            setModelAlertOverride(`下载失败：${st.last_error}`);
          } else {
            setModelAlertOverride("");
            setModelsStatusNote("");
            await refreshConfigAndLists();
          }
        }
      } catch {
        stopPolling();
        setModelDownloading(false);
      }
    }, 3000);
  }, [refreshConfigAndLists, stopPolling]);

  const saveLlmProfile = useCallback(
    async (payload: {
      profile_name: string;
      provider: LLMProviderName;
      base_url: string;
      api_key: string;
      model: string;
      max_tokens: number;
      summary_detail_level: DetailLevel;
    }) => {
      await configApi.updateLlm({ ...payload, set_active: true });
      await refreshConfigAndLists();
    },
    [refreshConfigAndLists],
  );

  const updateSummaryDetail = useCallback(
    async (level: DetailLevel) => {
      await configApi.updateSummaryDetail(level);
      setConfig((prev) =>
        prev
          ? {
              ...prev,
              llm: { ...prev.llm, summary_detail_level: level },
            }
          : prev,
      );
    },
    [],
  );

  const updateLanguage = useCallback(
    async (language: string) => {
      await configApi.updateAsr({ language });
      setConfig((prev) =>
        prev
          ? {
              ...prev,
              asr: { ...prev.asr, language },
            }
          : prev,
      );
    },
    [],
  );

  const saveAsrConfig = useCallback(
    async (payload: {
      provider: ASRProviderName;
      device: string;
      language: string;
      enable_speech_gate: boolean;
      hotwords: string;
    }) => {
      await configApi.updateAsr(payload);
      await refreshConfigAndLists();
    },
    [refreshConfigAndLists],
  );

  const updatePowerThreads = useCallback(async (threads: number) => {
    await configApi.updatePower(threads);
    setConfig((prev) =>
      prev
        ? {
            ...prev,
            asr: { ...prev.asr, sherpa_num_threads: threads },
            speaker: { ...prev.speaker, sherpa_num_threads: threads },
          }
        : prev,
    );
  }, []);

  const syncAudioChannels = useCallback((channels: AudioChannelsConfig) => {
    setConfig((prev) =>
      prev
        ? {
            ...prev,
            audio: { enable_mic: channels.enable_mic, enable_loopback: channels.enable_loopback },
          }
        : prev,
    );
  }, []);

  const updateAudioChannels = useCallback(async (payload: Partial<AudioChannelsConfig>) => {
    const res = await configApi.updateAudioChannels(payload);
    setConfig((prev) =>
      prev
        ? {
            ...prev,
            audio: { enable_mic: res.enable_mic, enable_loopback: res.enable_loopback },
          }
        : prev,
    );
    return res;
  }, []);

  const updateSpeakerSettings = useCallback(
    async (payload: {
      local_multi_speaker: boolean;
      enable_speaker_split: boolean;
      cluster_match_threshold: number;
    }) => {
      await configApi.updateSpeaker(payload);
      setConfig((prev) =>
        prev
          ? {
              ...prev,
              speaker: { ...prev.speaker, ...payload },
            }
          : prev,
      );
    },
    [],
  );

  const enrollVoiceprint = useCallback(
    async (displayName: string, role: string) => {
      const res = await configApi.enrollVoiceprint({
        display_name: displayName,
        role: role || "团队成员",
        duration_seconds: 3.0,
      });
      await refreshConfigAndLists();
      return res;
    },
    [refreshConfigAndLists],
  );

  const deleteVoiceprint = useCallback(
    async (speakerId: string) => {
      await configApi.deleteVoiceprint(speakerId);
      await refreshConfigAndLists();
    },
    [refreshConfigAndLists],
  );

  return {
    config,
    voiceprints,
    modelDownloading,
    modelAlertOverride,
    modelsStatusNote,
    refreshConfigAndLists,
    switchRuntimeMode,
    triggerModelDownload,
    saveLlmProfile,
    testLlm: configApi.testLlm,
    revealLlmKey: configApi.revealLlmKey,
    updateSummaryDetail,
    updateLanguage,
    saveAsrConfig,
    updatePowerThreads,
    syncAudioChannels,
    updateAudioChannels,
    updateSpeakerSettings,
    enrollVoiceprint,
    deleteVoiceprint,
  };
}
