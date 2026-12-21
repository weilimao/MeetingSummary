import { useCallback, useEffect, useRef, useState } from "react";
import { configApi } from "../api/configApi";
import { quickAnswerApi } from "../api/quickAnswerApi";
import { prepareVoiceprintAudioPayload } from "../utils/audioFile";
import type {
  AppConfigPayload,
  ASRProviderName,
  AudioChannelsConfig,
  AudioDevicePreferences,
  AudioDevicesListResponse,
  DownloadProgressInfo,
  LLMProviderName,
  McpConnectionInfo,
  QuickAnswerRoleConfig,
  RegisteredVoiceprint,
  RuntimeMode,
  StorageLocationUpdateResult,
} from "../types/config";
import type { DetailLevel } from "../types/meeting";

export function useAppSettings() {
  const [config, setConfig] = useState<AppConfigPayload | null>(null);
  const [audioDevicesInfo, setAudioDevicesInfo] = useState<AudioDevicesListResponse | null>(null);
  const [audioDevicesLoading, setAudioDevicesLoading] = useState(false);
  const [voiceprints, setVoiceprints] = useState<RegisteredVoiceprint[]>([]);
  const [mcpInfo, setMcpInfo] = useState<McpConnectionInfo | null>(null);
  const [modelDownloading, setModelDownloading] = useState(false);
  const [modelAlertOverride, setModelAlertOverride] = useState<string>("");
  const [modelsStatusNote, setModelsStatusNote] = useState<string>("");
  const [modelProgress, setModelProgress] = useState<DownloadProgressInfo | null>(null);
  const [gpuModelDownloading, setGpuModelDownloading] = useState(false);
  const [gpuModelAlertOverride, setGpuModelAlertOverride] = useState<string>("");
  const [gpuModelsStatusNote, setGpuModelsStatusNote] = useState<string>("");
  const [gpuModelProgress, setGpuModelProgress] = useState<DownloadProgressInfo | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const gpuPollTimerRef = useRef<number | null>(null);
  const modelPollBusyRef = useRef(false);
  const gpuPollBusyRef = useRef(false);
  const [quickAnswerRole, setQuickAnswerRole] = useState<QuickAnswerRoleConfig>({
    role_name: "",
    role_prompt: "",
  });
  const quickAnswerRoleSeqRef = useRef(0);

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    modelPollBusyRef.current = false;
  }, []);

  const stopGpuPolling = useCallback(() => {
    if (gpuPollTimerRef.current !== null) {
      window.clearInterval(gpuPollTimerRef.current);
      gpuPollTimerRef.current = null;
    }
    gpuPollBusyRef.current = false;
  }, []);

  const refreshConfigAndListsRef = useRef<(() => Promise<AppConfigPayload>) | null>(null);

  const startModelPolling = useCallback(() => {
    stopPolling();
    pollTimerRef.current = window.setInterval(async () => {
      if (modelPollBusyRef.current) return;
      modelPollBusyRef.current = true;
      try {
        const st = await configApi.getModelsStatus();
        if (st.progress) {
          setModelProgress(st.progress);
          if (st.progress.stage_message) {
            setModelsStatusNote(st.progress.stage_message);
            setModelAlertOverride(st.progress.stage_message);
          }
        }
        if (!st.downloading) {
          stopPolling();
          setModelDownloading(false);
          if (st.last_error) {
            setModelsStatusNote(`下载失败：${st.last_error}`);
            setModelAlertOverride(`下载失败：${st.last_error}`);
          } else {
            setModelProgress(null);
            setModelAlertOverride("");
            setModelsStatusNote("");
            await refreshConfigAndListsRef.current?.();
          }
        }
      } catch {
        stopPolling();
        setModelDownloading(false);
      } finally {
        modelPollBusyRef.current = false;
      }
    }, 800);
  }, [stopPolling]);

  const startGpuPolling = useCallback(() => {
    stopGpuPolling();
    gpuPollTimerRef.current = window.setInterval(async () => {
      if (gpuPollBusyRef.current) return;
      gpuPollBusyRef.current = true;
      try {
        const st = await configApi.getGpuModelsStatus();
        if (st.progress) {
          setGpuModelProgress(st.progress);
        }
        const stageText = st.progress?.stage_message || st.stage_message || "";
        if (stageText) {
          setGpuModelsStatusNote(stageText);
          setGpuModelAlertOverride(stageText);
        }
        if (!st.downloading) {
          stopGpuPolling();
          setGpuModelDownloading(false);
          if (st.last_error) {
            setGpuModelsStatusNote(`下载失败：${st.last_error}`);
            setGpuModelAlertOverride(`下载失败：${st.last_error}`);
          } else {
            setGpuModelProgress(null);
            setGpuModelAlertOverride("");
            setGpuModelsStatusNote("独显大模型权重已全部下载并缓存就绪。");
            await refreshConfigAndListsRef.current?.();
          }
        }
      } catch {
        stopGpuPolling();
        setGpuModelDownloading(false);
      } finally {
        gpuPollBusyRef.current = false;
      }
    }, 800);
  }, [stopGpuPolling]);

  const refreshConfigAndLists = useCallback(async () => {
    const seqAtStart = quickAnswerRoleSeqRef.current;
    const [cfg, vpData, mcpData] = await Promise.all([
      configApi.getConfig(),
      configApi.listVoiceprints(),
      configApi.getMcpInfo().catch(() => null),
    ]);
    setConfig(cfg);
    if (seqAtStart === quickAnswerRoleSeqRef.current && cfg.quick_answer) {
      setQuickAnswerRole({
        role_name: cfg.quick_answer.role_name || "",
        role_prompt: cfg.quick_answer.role_prompt || "",
      });
    }
    setVoiceprints(vpData.voiceprints || []);
    if (mcpData && typeof mcpData.http_url === "string") {
      setMcpInfo(mcpData);
    }
    if (cfg.models?.downloading) {
      setModelDownloading(true);
      setModelProgress(cfg.models.progress || null);
      if (cfg.models.progress?.stage_message) {
        setModelsStatusNote(cfg.models.progress.stage_message);
        setModelAlertOverride(cfg.models.progress.stage_message);
      }
      if (pollTimerRef.current === null) {
        startModelPolling();
      }
    }
    if (cfg.gpu_models?.downloading) {
      setGpuModelDownloading(true);
      setGpuModelProgress(cfg.gpu_models.progress || null);
      const stageText = cfg.gpu_models.progress?.stage_message || cfg.gpu_models.stage_message || "";
      if (stageText) {
        setGpuModelsStatusNote(stageText);
        setGpuModelAlertOverride(stageText);
      }
      if (gpuPollTimerRef.current === null) {
        startGpuPolling();
      }
    }
    return cfg;
  }, [startGpuPolling, startModelPolling]);

  refreshConfigAndListsRef.current = refreshConfigAndLists;

  useEffect(() => {
    refreshConfigAndLists().catch(() => {
      // Initial fetch failure is handled gracefully in UI alerts.
    });
    return () => {
      stopPolling();
      stopGpuPolling();
    };
  }, [refreshConfigAndLists, stopGpuPolling, stopPolling]);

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
    setModelAlertOverride(res.progress?.stage_message || "正在后台下载离线模型（约 256MB），请稍候...");
    setModelProgress(res.progress || null);
    setModelDownloading(true);
    startModelPolling();
  }, [startModelPolling]);

  const triggerGpuModelDownload = useCallback(async () => {
    const res = await configApi.downloadGpuModels();
    setGpuModelsStatusNote(res.message);
    setGpuModelAlertOverride(
      res.progress?.stage_message ||
        "正在后台下载独显大模型权重（Paraformer-zh + ct-punc + CAM++），首次约需数分钟...",
    );
    setGpuModelProgress(res.progress || null);
    setGpuModelDownloading(true);
    startGpuPolling();
  }, [startGpuPolling]);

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
      await configApi.updateSummaryConfig({ summary_detail_level: level });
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

  const updateIncrementalEnabled = useCallback(async (enabled: boolean) => {
    const res = await configApi.updateSummaryConfig({ enable_incremental_summary: enabled });
    setConfig((prev) =>
      prev
        ? {
            ...prev,
            llm: {
              ...prev.llm,
              enable_incremental_summary: res.enable_incremental_summary ?? enabled,
            },
          }
        : prev,
    );
    return res;
  }, []);

  const updateIncrementalSettings = useCallback(
    async (payload: {
      summary_interval_seconds?: number;
      summary_min_new_turns?: number;
    }) => {
      const res = await configApi.updateSummaryConfig(payload);
      setConfig((prev) =>
        prev
          ? {
              ...prev,
              llm: {
                ...prev.llm,
                summary_interval_seconds:
                  res.summary_interval_seconds ??
                  payload.summary_interval_seconds ??
                  prev.llm.summary_interval_seconds,
                summary_min_new_turns:
                  res.summary_min_new_turns ??
                  payload.summary_min_new_turns ??
                  prev.llm.summary_min_new_turns,
              },
            }
          : prev,
      );
      return res;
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

  const refreshAudioDevices = useCallback(async () => {
    setAudioDevicesLoading(true);
    try {
      const info = await configApi.getAudioDevices();
      setAudioDevicesInfo(info);
      return info;
    } finally {
      setAudioDevicesLoading(false);
    }
  }, []);

  const updateAudioChannels = useCallback(
    async (payload: Partial<AudioChannelsConfig & AudioDevicePreferences>) => {
      const res = await configApi.updateAudioChannels(payload);
      setConfig((prev) =>
        prev
          ? {
              ...prev,
              audio: { enable_mic: res.enable_mic, enable_loopback: res.enable_loopback },
              audio_device_preferences: {
                mic_device_name:
                  res.mic_device_name ?? prev.audio_device_preferences?.mic_device_name ?? "",
                loopback_device_name:
                  res.loopback_device_name ??
                  prev.audio_device_preferences?.loopback_device_name ??
                  "",
              },
            }
          : prev,
      );
      return res;
    },
    [],
  );

  const updateSpeakerSettings = useCallback(
    async (payload: {
      local_multi_speaker: boolean;
      enable_speaker_split: boolean;
      cluster_match_threshold: number;
      registry_match_threshold?: number;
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

  const updateQuickAnswerRole = useCallback(async (payload: QuickAnswerRoleConfig) => {
    quickAnswerRoleSeqRef.current += 1;
    const res = await quickAnswerApi.updateConfig(payload);
    const nextRole = {
      role_name: res.role_name || "",
      role_prompt: res.role_prompt || "",
    };
    setQuickAnswerRole(nextRole);
    setConfig((prev) => (prev ? { ...prev, quick_answer: nextRole } : prev));
    return res;
  }, []);

  const enrollVoiceprint = useCallback(
    async (displayName: string, role: string, durationSeconds = 4.0) => {
      const res = await configApi.enrollVoiceprint({
        display_name: displayName,
        role: role || "团队成员",
        duration_seconds: durationSeconds,
      });
      await refreshConfigAndLists();
      return res;
    },
    [refreshConfigAndLists],
  );

  const importVoiceprint = useCallback(
    async (displayName: string, role: string, file: File) => {
      const prepared = await prepareVoiceprintAudioPayload(file);
      const res = await configApi.importVoiceprint({
        display_name: displayName,
        role: role || "团队成员",
        filename: prepared.filename,
        audio_base64: prepared.audioBase64,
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

  const updateStorageLocation = useCallback(
    async (payload: {
      data_dir: string;
      migrate_existing: boolean;
      reset_to_default?: boolean;
    }): Promise<StorageLocationUpdateResult> => {
      const res = await configApi.updateStorageLocation(payload);
      await refreshConfigAndLists();
      return res;
    },
    [refreshConfigAndLists],
  );

  return {
    config,
    audioDevicesInfo,
    audioDevicesLoading,
    quickAnswerRole,
    voiceprints,
    mcpInfo,
    modelDownloading,
    modelAlertOverride,
    modelsStatusNote,
    modelProgress,
    gpuModelDownloading,
    gpuModelAlertOverride,
    gpuModelsStatusNote,
    gpuModelProgress,
    refreshConfigAndLists,
    switchRuntimeMode,
    triggerModelDownload,
    triggerGpuModelDownload,
    saveLlmProfile,
    testLlm: configApi.testLlm,
    fetchLlmModels: configApi.fetchLlmModels,
    revealLlmKey: configApi.revealLlmKey,
    updateSummaryDetail,
    updateIncrementalEnabled,
    updateIncrementalSettings,
    updateLanguage,
    saveAsrConfig,
    updatePowerThreads,
    syncAudioChannels,
    refreshAudioDevices,
    updateAudioChannels,
    updateSpeakerSettings,
    updateQuickAnswerRole,
    enrollVoiceprint,
    importVoiceprint,
    deleteVoiceprint,
    updateStorageLocation,
  };
}
