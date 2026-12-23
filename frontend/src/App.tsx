import { App as AntdApp, ConfigProvider, Tabs, theme } from "antd";
import zhCN from "antd/locale/zh_CN";
import { useEffect, useState } from "react";
import { meetingApi } from "./api/meetingApi";
import { AboutView, AppUpdateDialogs } from "./components/about/AppUpdateViews";
import { HistoryPanel } from "./components/history/HistoryPanel";
import { TopControlBar } from "./components/layout/TopControlBar";
import { buildWorkbenchNavItems, type NavKey } from "./components/layout/workbenchNav";
import { ArchivePreviewModal } from "./components/modals/ArchivePreviewModal";
import { MergedSummaryModal } from "./components/modals/MergedSummaryModal";
import { RenameMeetingModal } from "./components/modals/RenameMeetingModal";
import { RenameSpeakerModal } from "./components/modals/RenameSpeakerModal";
import { GpuSetupModal } from "./components/settings/GpuSetupModal";
import { McpGuideCard } from "./components/settings/McpGuideCard";
import { QuickAnswerFloatingView } from "./components/quickAnswer/QuickAnswerFloatingView";
import { QuickAnswerPanel } from "./components/quickAnswer/QuickAnswerPanel";
import { SettingsPanel } from "./components/settings/SettingsPanel";
import { SummaryPanel } from "./components/summary/SummaryPanel";
import { TranscriptPanel } from "./components/transcript/TranscriptPanel";
import { createDesktopUpdateBridge, type DesktopUpdateBridge } from "./desktop/desktopUpdateBridge";
import {
  createDesktopWindowBridge,
  resolveDesktopBridgeCredentials,
  type DesktopWindowBridge,
} from "./desktop/desktopWindowBridge";
import { useAppSettings } from "./hooks/useAppSettings";
import { useAppUpdater } from "./hooks/useAppUpdater";
import { useFloatingMode } from "./hooks/useFloatingMode";
import { useGpuRuntime } from "./hooks/useGpuRuntime";
import { useMeetingWorkspace } from "./hooks/useMeetingWorkspace";
import { useMergedAndVoiceQa } from "./hooks/useMergedAndVoiceQa";
import { useQuickAnswer } from "./hooks/useQuickAnswer";
import { useSystemTheme } from "./hooks/useSystemTheme";
import { useTurnAudioStorage } from "./hooks/useTurnAudioStorage";
import { useViewport } from "./hooks/useViewport";
import type {
  DetailLevel,
  SaveBannerInfo,
  SingleQaSourceKind,
  SpeakerProfile,
} from "./types/meeting";
import { downloadMeetingArchive } from "./utils/clipboard";

function WorkbenchContent({
  desktopBridge,
  updateBridge,
}: {
  desktopBridge: DesktopWindowBridge;
  updateBridge: DesktopUpdateBridge;
}) {
  const { message } = AntdApp.useApp();
  const { isDesktopSplit, isCompact } = useViewport();
  const settings = useAppSettings();
  const gpuRuntime = useGpuRuntime({
    onRuntimeChanged: async () => {
      await settings.refreshConfigAndLists();
    },
  });
  const ws = useMeetingWorkspace({ onAudioChannelsSync: settings.syncAudioChannels });
  const turnAudio = useTurnAudioStorage();
  const mergedQa = useMergedAndVoiceQa();
  const floatingMode = useFloatingMode(desktopBridge);
  const updater = useAppUpdater(updateBridge, {
    suppressAutoPopup: ws.isRunning,
    onUpdateFound: (version) => message.info(`发现新版本 v${version}，可在「关于」页查看并升级`),
  });
  const quickAnswerRoleName = settings.quickAnswerRole.role_name;
  const quickAnswerRolePrompt = settings.quickAnswerRole.role_prompt;
  const quickAnswer = useQuickAnswer({
    currentMeetingId: ws.currentMeetingId,
    roleName: quickAnswerRoleName,
    rolePrompt: quickAnswerRolePrompt,
  });

  const [navKey, setNavKey] = useState<NavKey>("workbench");
  const [editingSpeaker, setEditingSpeaker] = useState<SpeakerProfile | null>(null);
  const [editingSavedBanner, setEditingSavedBanner] = useState<SaveBannerInfo | null>(null);
  const [renamingSaved, setRenamingSaved] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [gpuSetupOpen, setGpuSetupOpen] = useState(false);

  const openGpuSetupWizard = () => {
    setGpuSetupOpen(true);
    if (settings.config?.capabilities?.platform !== "darwin") {
      gpuRuntime.refreshStatus().catch(() => {});
    }
  };
  const [singleQaSourceKind, setSingleQaSourceKind] = useState<SingleQaSourceKind>("turns");
  const [micSwitching, setMicSwitching] = useState(false);
  const [loopbackSwitching, setLoopbackSwitching] = useState(false);
  const [incrementalSwitching, setIncrementalSwitching] = useState(false);

  // Sync navigation key smoothly when crossing desktop/narrow breakpoint
  useEffect(() => {
    if (isDesktopSplit && (navKey === "transcript" || navKey === "summary")) {
      setNavKey("workbench");
    } else if (!isDesktopSplit && navKey === "workbench") {
      setNavKey("transcript");
    }
  }, [isDesktopSplit, navKey]);

  // Reset single-meeting QA source kind if active meeting changes and selected summary doesn't exist
  useEffect(() => {
    if (singleQaSourceKind === "final" && !ws.summaries.final?.content_markdown) {
      setSingleQaSourceKind("turns");
    } else if (singleQaSourceKind === "incremental" && !ws.summaries.incremental?.content_markdown) {
      setSingleQaSourceKind("turns");
    }
  }, [ws.currentMeetingId, ws.summaries.final, ws.summaries.incremental, singleQaSourceKind]);

  const detailLevel: DetailLevel = settings.config?.llm?.summary_detail_level || "detailed";
  const enableIncrementalSummary = settings.config?.llm?.enable_incremental_summary ?? true;
  const summaryIntervalSeconds = settings.config?.llm?.summary_interval_seconds ?? 90;
  const summaryMinNewTurns = settings.config?.llm?.summary_min_new_turns ?? 12;
  const enableMic = settings.config?.audio?.enable_mic ?? true;
  const enableLoopback = settings.config?.audio?.enable_loopback ?? true;

  const handleToggleListen = async () => {
    if (!ws.isRunning && !enableMic && !enableLoopback) {
      message.warning("请至少开启「本地麦克风」或「远端声音」中的一个监听通道");
      return;
    }
    try {
      await ws.toggleListening();
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const handleToggleMic = async (enabled: boolean) => {
    setMicSwitching(true);
    try {
      const res = await settings.updateAudioChannels({ enable_mic: enabled });
      if (res.audio_devices) ws.setAudioDevices(res.audio_devices);
      message.success(enabled ? "已开启本地麦克风监听" : "已关闭本地麦克风监听");
    } catch (err) {
      message.error(`切换本地麦克风失败：${(err as Error).message}`);
    } finally {
      setMicSwitching(false);
    }
  };

  const handleToggleLoopback = async (enabled: boolean) => {
    setLoopbackSwitching(true);
    try {
      const res = await settings.updateAudioChannels({ enable_loopback: enabled });
      if (res.audio_devices) ws.setAudioDevices(res.audio_devices);
      message.success(enabled ? "已开启远端声音监听" : "已关闭远端声音监听");
    } catch (err) {
      message.error(`切换远端声音失败：${(err as Error).message}`);
    } finally {
      setLoopbackSwitching(false);
    }
  };

  const handleSaveAudioDevicePreferences = async (patch: {
    mic_device_name?: string;
    loopback_device_name?: string;
  }) => {
    try {
      const res = await settings.updateAudioChannels(patch);
      if (res.audio_devices) ws.setAudioDevices(res.audio_devices);
      message.success(ws.isRunning ? "已切换音频设备并热生效" : "已保存音频设备偏好");
    } catch (err) {
      message.error(`切换音频设备失败：${(err as Error).message}`);
      throw err;
    }
  };

  const handleSwitchMode = async (mode: "light_cpu" | "gpu_large"): Promise<boolean> => {
    const gpuReady = Boolean(
      settings.config?.capabilities.funasr_installed ||
        settings.config?.capabilities.gpu_runtime_installed ||
        gpuRuntime.status?.installed,
    );
    if (mode === "gpu_large" && settings.config && !gpuReady) {
      openGpuSetupWizard();
      return false;
    }
    try {
      await settings.switchRuntimeMode(mode);
      message.success(
        `已切换为：${
          mode === "gpu_large" ? "独立显卡大模型模式 (FunASR)" : "通用无独显模式 (sherpa-onnx)"
        }`,
      );
      return true;
    } catch (err) {
      const msg = (err as Error).message;
      if (mode === "gpu_large") {
        openGpuSetupWizard();
        message.warning(msg);
      } else {
        message.error(msg);
      }
      return false;
    }
  };

  const handleLanguageChange = async (code: string) => {
    try {
      await settings.updateLanguage(code);
      const matched = settings.config?.asr.language_presets.find((p) => p.code === code);
      message.success(`已切换识别语言：${matched?.label || code}`);
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const handleToggleIncrementalSummary = async (enabled: boolean) => {
    setIncrementalSwitching(true);
    try {
      await settings.updateIncrementalEnabled(enabled);
      message.success(
        enabled ? "已开启增量生成会议纪要" : "已关闭增量生成会议纪要",
      );
    } catch (err) {
      message.error(`切换增量纪要开关失败：${(err as Error).message}`);
    } finally {
      setIncrementalSwitching(false);
    }
  };

  const handleSaveIncrementalSettings = async (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => {
    const res = await settings.updateIncrementalSettings(payload);
    message.success(
      `已更新增量触发条件：每满 ${res.summary_interval_seconds ?? payload.summary_interval_seconds} 秒且新增 ${res.summary_min_new_turns ?? payload.summary_min_new_turns} 条`,
    );
    return res;
  };

  const handleDetailLevelChange = async (level: DetailLevel) => {
    try {
      await settings.updateSummaryDetail(level);
      ws.setSummaryProgress(`已更新纪要输出篇幅档位：${level}`);
      window.setTimeout(() => {
        if (!ws.isSummarizing) ws.setSummaryProgress("");
      }, 2500);
    } catch (err) {
      ws.setSummaryProgress(`篇幅设置保存失败：${(err as Error).message}`);
    }
  };

  const handleExportMeeting = async (meetingId: string, title: string) => {
    try {
      await downloadMeetingArchive(meetingId, title);
      message.success("已导出会议归档 .md");
    } catch (err) {
      message.error(`导出失败：${(err as Error).message}`);
    }
  };

  const handleSaveSpeakerRename = async (payload: {
    speaker_id: string;
    display_name: string;
    role: string;
    persist_voiceprint: boolean;
  }) => {
    if (!ws.currentMeetingId) return;
    try {
      await meetingApi.renameSpeaker(ws.currentMeetingId, payload);
      setEditingSpeaker(null);
      await settings.refreshConfigAndLists();
      message.success("已更新发言人信息");
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const navItems = buildWorkbenchNavItems(isDesktopSplit, { aboutBadge: updater.hasUpdate });

  const handleMergeAndAsk = async (meetingIds: string[]) => {
    try {
      const ctx = await mergedQa.loadMergedContext(meetingIds);
      ws.clearQaAnswer();
      setNavKey(isDesktopSplit ? "workbench" : "summary");
      const msg =
        ctx.skipped.length > 0
          ? `已合并 ${ctx.sources.length} 场内容（跳过 ${ctx.skipped.length} 场空记录：${ctx.skipped
              .map((s) => s.title)
              .join("、")}）`
          : `已合并 ${ctx.sources.length} 场会议内容，可直接提问或语音识别远程问题`;
      message.success(msg);
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const handlePreviewMerged = async (meetingIds: string[]) => {
    try {
      await mergedQa.openMergedPreview(meetingIds);
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const handleConfirmRenameSaved = async (nextTitle: string) => {
    if (!editingSavedBanner) return;
    setRenamingSaved(true);
    try {
      await ws.renameMeeting(editingSavedBanner.meetingId, nextTitle);
      setEditingSavedBanner(null);
      message.success("已更新会议名称");
    } catch (err) {
      message.error(`重命名失败：${(err as Error).message}`);
    } finally {
      setRenamingSaved(false);
    }
  };

  const syncMergedContextAfterDeletion = (deletedIds: string[]) => {
    if (!mergedQa.mergedContext || deletedIds.length === 0) return;
    const deletedSet = new Set(deletedIds);
    const touched = mergedQa.mergedContext.meetingIds.some((mid) => deletedSet.has(mid));
    if (!touched) return;
    const remaining = mergedQa.mergedContext.meetingIds.filter((mid) => !deletedSet.has(mid));
    if (remaining.length === 0) {
      mergedQa.clearMergedContext();
    } else {
      mergedQa.loadMergedContext(remaining).catch(() => mergedQa.clearMergedContext());
    }
  };

  const handleCloseMeetingView = () => {
    const preserveQa = Boolean(mergedQa.mergedContext);
    if (!ws.closeCurrentMeeting({ preserveQa })) {
      message.warning("正在监听中，请先点击「停止监听」");
      return;
    }
    setSingleQaSourceKind("turns");
    setPreviewOpen(false);
    setEditingSpeaker(null);
    setEditingSavedBanner(null);
  };

  const handleToggleTurnAudio = async (enabled: boolean) => {
    try {
      await turnAudio.update({ enable_turn_audio: enabled });
      message.success(
        enabled
          ? "已开启逐字稿原声录音存储（仅对开启后的新发言生效）"
          : "已关闭逐字稿原声录音存储（新发言仅保存文字）",
      );
    } catch (err) {
      message.error(`切换录音存储失败：${(err as Error).message}`);
    }
  };

  const transcriptView = (
    <TranscriptPanel
      turns={ws.turns}
      speakers={ws.speakers}
      onSelectSpeaker={setEditingSpeaker}
      enableTurnAudio={turnAudio.enabled}
      turnAudioSwitching={turnAudio.saving}
      onToggleTurnAudio={handleToggleTurnAudio}
    />
  );

  const summaryView = (
    <SummaryPanel
      hasMeeting={Boolean(ws.currentMeetingId)}
      meetingTitle={ws.meetingTitle}
      turnCount={ws.turns.length}
      isSummarizing={ws.isSummarizing}
      enableIncrementalSummary={enableIncrementalSummary}
      incrementalSwitching={incrementalSwitching}
      summaryIntervalSeconds={summaryIntervalSeconds}
      summaryMinNewTurns={summaryMinNewTurns}
      onToggleIncrementalSummary={handleToggleIncrementalSummary}
      onSaveIncrementalSettings={handleSaveIncrementalSettings}
      summaries={ws.summaries}
      activeSummaryTab={ws.activeSummaryTab}
      onChangeSummaryTab={ws.setActiveSummaryTab}
      summaryViewMode={ws.summaryViewMode}
      onChangeViewMode={ws.setSummaryViewMode}
      activeMarkdown={ws.activeSummaryMarkdown}
      summaryProgress={ws.summaryProgress}
      detailLevel={detailLevel}
      detailPresets={settings.config?.llm?.detail_level_presets || []}
      onChangeDetailLevel={handleDetailLevelChange}
      onRunSummary={(inc) => ws.runSummary(inc, detailLevel)}
      qaMode={ws.qaMode}
      onChangeQaMode={ws.setQaMode}
      qaTurns={ws.qaTurns}
      qaQuestion={ws.qaQuestion}
      qaAnswer={ws.qaAnswer}
      qaLoading={ws.qaLoading}
      onClearQaAnswer={ws.clearQaAnswer}
      singleQaSourceKind={singleQaSourceKind}
      onChangeSingleQaSourceKind={setSingleQaSourceKind}
      onAskQuestion={(q) =>
        ws.askQuestion(q, {
          mergedMeetingIds: mergedQa.mergedContext?.meetingIds,
          preferKind: mergedQa.mergedContext?.preferKind,
          sourceOverrides: mergedQa.mergedContext?.sourceOverrides,
          singleSourceKind: singleQaSourceKind,
          mode: ws.qaMode,
        })
      }
      mergedContext={mergedQa.mergedContext}
      onChangeMergedSourceKind={(id, kind) => {
        mergedQa.updateSourceOverride(id, kind).catch((err) => message.error((err as Error).message));
      }}
      onOpenMergedPreview={() => mergedQa.openMergedPreview()}
      onClearMergedContext={mergedQa.clearMergedContext}
      voiceRecording={mergedQa.voiceRecording}
      voiceTranscribing={mergedQa.voiceTranscribing}
      voiceElapsedSec={mergedQa.voiceElapsedSec}
      onStartVoiceQa={() => mergedQa.startVoiceRecord("remote_loopback")}
      onStopVoiceQa={mergedQa.stopVoiceRecord}
      onCancelVoiceQa={mergedQa.cancelVoiceRecord}
      onNotifySuccess={(msg) => message.success(msg)}
      onNotifyInfo={(msg) => message.info(msg)}
      onNotifyError={(msg) => message.error(msg)}
    />
  );

  const handleToggleQuickAnswerListening = () => {
    quickAnswer.toggleListening().catch((err) => message.error((err as Error).message));
  };

  const handleAskQuickAnswer = (q: string) => {
    quickAnswer.askQuickAnswer(q).catch((err) => message.error((err as Error).message));
  };

  const handleRetryQuickAnswer = (cardId: string) => {
    quickAnswer.retryQuickAnswer(cardId).catch((err) => message.error((err as Error).message));
  };

  const handleEnterFloating = async () => {
    try {
      const st = await floatingMode.enterFloating();
      if (!st.capture_excluded) {
        message.warning(
          st.capture_supported
            ? "已切换为浮窗，但未能开启共享屏幕隐藏"
            : "已切换为浮窗；当前系统低于 Win10 2004，无法在共享屏幕时隐藏",
        );
      }
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  const handleExitFloating = async () => {
    try {
      await floatingMode.exitFloating();
      setNavKey("quick_answer");
    } catch (err) {
      message.error((err as Error).message);
    }
  };

  if (floatingMode.floating) {
    return (
      <QuickAnswerFloatingView
        listening={quickAnswer.listening}
        switchingListen={quickAnswer.switchingListen}
        remoteRms={quickAnswer.remoteRms}
        threshold={quickAnswer.threshold}
        error={quickAnswer.error}
        onDismissError={() => quickAnswer.setError("")}
        autoAnswer={quickAnswer.autoAnswer}
        onToggleAutoAnswer={quickAnswer.setAutoAnswer}
        responseStyle={quickAnswer.responseStyle}
        onChangeResponseStyle={quickAnswer.setResponseStyle}
        transcripts={quickAnswer.transcripts}
        qaCards={quickAnswer.qaCards}
        captureExcluded={floatingMode.captureExcluded}
        captureSupported={floatingMode.captureSupported}
        exiting={floatingMode.switching}
        onToggleListening={handleToggleQuickAnswerListening}
        onAskQuickAnswer={handleAskQuickAnswer}
        onRetryQuickAnswer={handleRetryQuickAnswer}
        onRemoveCard={quickAnswer.removeCard}
        onExitFloating={handleExitFloating}
        onNotifySuccess={(m) => message.success(m)}
      />
    );
  }

  return (
    <div className="app-workbench">
      <TopControlBar
        meetingTitle={ws.meetingTitle}
        onMeetingTitleChange={ws.setMeetingTitle}
        onCommitTitle={ws.commitTitleChange}
        isRunning={ws.isRunning}
        isStopping={ws.isStopping}
        hasMeeting={Boolean(ws.currentMeetingId)}
        onToggleListen={handleToggleListen}
        runtimeMode={settings.config?.runtime_mode || "light_cpu"}
        onSwitchRuntimeMode={handleSwitchMode}
        language={settings.config?.asr?.language || "zh_en"}
        languagePresets={settings.config?.asr?.language_presets || []}
        onChangeLanguage={handleLanguageChange}
        models={settings.config?.models || null}
        modelAlertOverride={settings.modelAlertOverride}
        modelDownloading={settings.modelDownloading}
        modelProgress={settings.modelProgress}
        onDownloadModels={() =>
          settings.triggerModelDownload().catch((e) => message.error((e as Error).message))
        }
        gpuModels={settings.config?.gpu_models || null}
        gpuModelAlertOverride={settings.gpuModelAlertOverride}
        gpuModelDownloading={settings.gpuModelDownloading}
        gpuModelProgress={settings.gpuModelProgress}
        onDownloadGpuModels={() =>
          settings.triggerGpuModelDownload().catch((e) => message.error((e as Error).message))
        }
        onOpenGpuSetup={openGpuSetupWizard}
        audioDevices={ws.audioDevices}
        meters={ws.meters}
        enableMic={enableMic}
        enableLoopback={enableLoopback}
        micSwitching={micSwitching}
        loopbackSwitching={loopbackSwitching}
        onToggleMic={handleToggleMic}
        onToggleLoopback={handleToggleLoopback}
        audioDevicePreferences={settings.config?.audio_device_preferences}
        audioDevicesInfo={settings.audioDevicesInfo}
        audioDevicesLoading={settings.audioDevicesLoading}
        platform={settings.config?.capabilities?.platform}
        onRefreshAudioDevices={settings.refreshAudioDevices}
        onSaveAudioDevicePreferences={handleSaveAudioDevicePreferences}
        pipelineError={ws.pipelineError}
        onDismissPipelineError={() => ws.setPipelineError("")}
        saveBanner={ws.saveBanner}
        onDismissSaveBanner={() => ws.setSaveBanner(null)}
        onEditSavedTitle={(info) => setEditingSavedBanner(info)}
        onGoSummaryDetail={() => setNavKey(isDesktopSplit ? "workbench" : "summary")}
        onGoHistory={() => {
          ws.refreshHistoryList().catch(() => {});
          setNavKey("history");
        }}
        onPreviewArchive={() => {
          if (ws.currentMeetingId) setPreviewOpen(true);
        }}
        onExportArchive={() => {
          if (ws.currentMeetingId) handleExportMeeting(ws.currentMeetingId, ws.meetingTitle);
        }}
        onCloseMeeting={handleCloseMeetingView}
        isCompact={isCompact}
      />

      <nav className="workbench-nav">
        <Tabs
          activeKey={navKey}
          items={navItems}
          onChange={(k) => setNavKey(k as NavKey)}
          size={isCompact ? "small" : "middle"}
        />
      </nav>

      <main className="workspace-body">
        {navKey === "workbench" && isDesktopSplit && (
          <div className="split-workbench">
            {transcriptView}
            {summaryView}
          </div>
        )}
        {navKey === "transcript" && !isDesktopSplit && transcriptView}
        {navKey === "summary" && !isDesktopSplit && summaryView}
        {navKey === "quick_answer" && (
          <QuickAnswerPanel
            listening={quickAnswer.listening}
            switchingListen={quickAnswer.switchingListen}
            mode={quickAnswer.mode}
            remoteRms={quickAnswer.remoteRms}
            threshold={quickAnswer.threshold}
            error={quickAnswer.error}
            onDismissError={() => quickAnswer.setError("")}
            autoAnswer={quickAnswer.autoAnswer}
            onToggleAutoAnswer={quickAnswer.setAutoAnswer}
            hasMeeting={Boolean(ws.currentMeetingId)}
            meetingTitle={ws.meetingTitle}
            hasFinalSummary={Boolean(ws.summaries.final?.content_markdown)}
            hasIncrementalSummary={Boolean(ws.summaries.incremental?.content_markdown)}
            includeMeetingContext={quickAnswer.includeMeetingContext}
            onToggleIncludeContext={quickAnswer.setIncludeMeetingContext}
            contextSourceKind={quickAnswer.contextSourceKind}
            onChangeContextSourceKind={quickAnswer.setContextSourceKind}
            responseStyle={quickAnswer.responseStyle}
            onChangeResponseStyle={quickAnswer.setResponseStyle}
            roleName={quickAnswerRoleName}
            rolePrompt={quickAnswerRolePrompt}
            onSaveRole={async (payload) => {
              try {
                await settings.updateQuickAnswerRole(payload);
              } catch (err) {
                message.error((err as Error).message);
                throw err;
              }
            }}
            transcripts={quickAnswer.transcripts}
            qaCards={quickAnswer.qaCards}
            onToggleListening={handleToggleQuickAnswerListening}
            onAskQuickAnswer={handleAskQuickAnswer}
            onRetryQuickAnswer={handleRetryQuickAnswer}
            onRemoveCard={quickAnswer.removeCard}
            onClearAll={quickAnswer.clearAll}
            onNotifySuccess={(m) => message.success(m)}
            floatingAvailable={floatingMode.available}
            floatingSwitching={floatingMode.switching}
            onEnterFloating={handleEnterFloating}
          />
        )}
        {navKey === "history" && (
          <HistoryPanel
            meetings={ws.historyList}
            currentMeetingId={ws.currentMeetingId}
            mergedLoading={mergedQa.mergedLoading}
            preferKind={mergedQa.preferKind}
            sourceOverrides={mergedQa.sourceOverrides}
            onChangePreferKind={(kind) => {
              mergedQa.updatePreferKind(kind).catch((err) => message.error((err as Error).message));
            }}
            onChangeSourceOverride={(id, kind) => {
              mergedQa.updateSourceOverride(id, kind).catch((err) => message.error((err as Error).message));
            }}
            onRefresh={() => ws.refreshHistoryList().catch((e) => message.error(e.message))}
            onOpenSummary={async (id) => {
              await ws.loadMeeting(id);
              setNavKey(isDesktopSplit ? "workbench" : "summary");
            }}
            onOpenTranscript={async (id) => {
              await ws.loadMeeting(id);
              setNavKey(isDesktopSplit ? "workbench" : "transcript");
            }}
            onCloseMeeting={handleCloseMeetingView}
            onExportMeeting={handleExportMeeting}
            onRenameMeeting={async (id, title) => {
              try {
                await ws.renameMeeting(id, title);
                message.success("已更新会议名称");
              } catch (err) {
                message.error(`重命名失败：${(err as Error).message}`);
                throw err;
              }
            }}
            onDeleteMeeting={async (id) => {
              try {
                await ws.deleteMeeting(id);
                syncMergedContextAfterDeletion([id]);
                message.success("已删除会议记录");
              } catch (err) {
                message.error(`删除失败：${(err as Error).message}`);
                throw err;
              }
            }}
            onDeleteMeetings={async (ids) => {
              const res = await ws.deleteMeetings(ids);
              syncMergedContextAfterDeletion(res.deletedIds);
              if (res.deletedIds.length > 0 && res.failedCount === 0) {
                message.success(`已批量删除 ${res.deletedIds.length} 场会议记录`);
              } else if (res.deletedIds.length > 0 && res.failedCount > 0) {
                message.warning(
                  `已删除 ${res.deletedIds.length} 场，另有 ${res.failedCount} 场删除失败`,
                );
              } else if (res.failedCount > 0) {
                message.error("批量删除失败，请稍后重试");
              }
              return res;
            }}
            onPreviewMerged={handlePreviewMerged}
            onMergeAndAsk={handleMergeAndAsk}
            onImportFiles={async (files) => {
              try {
                const res = await ws.importMeetings(files);
                const count = res.imported?.length || 0;
                const firstTitle = res.imported?.[0]?.title || "";
                message.success(
                  count === 1
                    ? `已导入「${firstTitle}」（${res.imported[0].turn_count} 条发言），已自动勾选`
                    : `已成功导入 ${count} 场会议记录，已自动勾选便于合并提问`,
                );
                if (res.errors && res.errors.length > 0) {
                  message.warning(
                    `部分文件未导入：${res.errors.map((e) => `${e.filename}(${e.error})`).join("、")}`,
                  );
                }
                return res;
              } catch (err) {
                message.error(`导入失败：${(err as Error).message}`);
                throw err;
              }
            }}
            onNotifySuccess={(m) => message.success(m)}
            onNotifyError={(m) => message.error(m)}
          />
        )}
        {navKey === "settings" && (
          <SettingsPanel
            config={settings.config}
            voiceprints={settings.voiceprints}
            summaryDetailLevel={detailLevel}
            modelsStatusNote={settings.modelsStatusNote}
            modelDownloading={settings.modelDownloading}
            modelProgress={settings.modelProgress}
            gpuModelsStatusNote={settings.gpuModelsStatusNote}
            gpuModelDownloading={settings.gpuModelDownloading}
            gpuModelProgress={settings.gpuModelProgress}
            onSaveLlm={settings.saveLlmProfile}
            onSaveIncrementalSettings={handleSaveIncrementalSettings}
            onTestLlm={settings.testLlm}
            onFetchLlmModels={settings.fetchLlmModels}
            onRevealLlmKey={settings.revealLlmKey}
            onSwitchRuntimeMode={handleSwitchMode}
            onUpdatePowerThreads={settings.updatePowerThreads}
            onDownloadModels={settings.triggerModelDownload}
            onDownloadGpuModels={settings.triggerGpuModelDownload}
            onOpenGpuSetup={openGpuSetupWizard}
            onSaveAsr={settings.saveAsrConfig}
            onUpdateSpeakerSettings={settings.updateSpeakerSettings}
            onEnrollVoiceprint={settings.enrollVoiceprint}
            onImportVoiceprint={settings.importVoiceprint}
            onDeleteVoiceprint={settings.deleteVoiceprint}
            onUpdateStorageLocation={settings.updateStorageLocation}
            turnAudioStorage={turnAudio}
            onNotifySuccess={(m) => message.success(m)}
            audioDevicesInfo={settings.audioDevicesInfo}
            audioDevicesLoading={settings.audioDevicesLoading}
            liveAudioDevices={ws.audioDevices}
            onRefreshAudioDevices={settings.refreshAudioDevices}
            onSaveAudioDevicePreferences={handleSaveAudioDevicePreferences}
            onStorageChanged={async (res) => {
              ws.closeCurrentMeeting({ preserveQa: false });
              await ws.refreshHistoryList();
              await turnAudio.refresh();
              message.success(
                res.migrated_existing
                  ? `已切换数据目录至 ${res.data_dir}（迁移 ${res.copied_files} 个文件）`
                  : `已切换数据目录至 ${res.data_dir}`,
              );
            }}
          />
        )}
        {navKey === "mcp" && (
          <div className="page-scroll-container">
            <McpGuideCard
              mcpInfo={settings.mcpInfo}
              onNotifySuccess={(m) => message.success(m)}
              onNotifyError={(m) => message.error(m)}
            />
          </div>
        )}
        {navKey === "about" && (
          <div className="page-scroll-container">
            <AboutView updater={updater} />
          </div>
        )}
      </main>

      <AppUpdateDialogs updater={updater} />

      <RenameSpeakerModal
        speaker={editingSpeaker}
        onCancel={() => setEditingSpeaker(null)}
        onSave={handleSaveSpeakerRename}
      />

      <ArchivePreviewModal
        open={previewOpen}
        meetingId={ws.currentMeetingId}
        meetingTitle={ws.meetingTitle}
        onClose={() => setPreviewOpen(false)}
        onNotifySuccess={(m) => message.success(m)}
        onNotifyError={(m) => message.error(m)}
      />

      <RenameMeetingModal
        open={Boolean(editingSavedBanner)}
        initialTitle={editingSavedBanner?.title || ""}
        confirmLoading={renamingSaved}
        onCancel={() => setEditingSavedBanner(null)}
        onConfirm={handleConfirmRenameSaved}
      />

      <MergedSummaryModal
        open={mergedQa.mergedPreviewOpen}
        mergedContext={mergedQa.mergedContext}
        onClose={mergedQa.closeMergedPreview}
        onNotifySuccess={(m) => message.success(m)}
      />

      <GpuSetupModal
        open={gpuSetupOpen}
        config={settings.config}
        gpuModelDownloading={settings.gpuModelDownloading}
        gpuModelsStatusNote={settings.gpuModelsStatusNote}
        gpuModelProgress={settings.gpuModelProgress}
        gpuRuntime={gpuRuntime}
        onClose={() => setGpuSetupOpen(false)}
        onRefreshStatus={async () => {
          await settings.refreshConfigAndLists();
        }}
        onDownloadGpuModels={settings.triggerGpuModelDownload}
        onEnableGpuMode={async () => {
          await settings.switchRuntimeMode("gpu_large");
          message.success("已切换为：独立显卡大模型模式 (FunASR)");
        }}
        onNotifySuccess={(m) => message.success(m)}
        onNotifyError={(m) => message.error(m)}
      />
    </div>
  );
}

export default function App() {
  const isDark = useSystemTheme();
  // Desktop credentials are consumed once from the URL hash and shared by the window + update bridges.
  const [desktopCredentials] = useState(() => resolveDesktopBridgeCredentials());
  const [desktopBridge] = useState(() => createDesktopWindowBridge({ credentials: desktopCredentials }));
  const [updateBridge] = useState(() => createDesktopUpdateBridge({ credentials: desktopCredentials }));

  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: {
          colorPrimary: isDark ? "#4582e6" : "#0052d9",
          borderRadius: 8,
          fontFamily:
            '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei UI", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
        },
      }}
    >
      <AntdApp>
        <WorkbenchContent desktopBridge={desktopBridge} updateBridge={updateBridge} />
      </AntdApp>
    </ConfigProvider>
  );
}
