import { App as AntdApp, ConfigProvider, Tabs, theme } from "antd";
import zhCN from "antd/locale/zh_CN";
import { useEffect, useState } from "react";
import { meetingApi } from "./api/meetingApi";
import { HistoryPanel } from "./components/history/HistoryPanel";
import { TopControlBar } from "./components/layout/TopControlBar";
import { buildWorkbenchNavItems, type NavKey } from "./components/layout/workbenchNav";
import { ArchivePreviewModal } from "./components/modals/ArchivePreviewModal";
import { MergedSummaryModal } from "./components/modals/MergedSummaryModal";
import { RenameMeetingModal } from "./components/modals/RenameMeetingModal";
import { RenameSpeakerModal } from "./components/modals/RenameSpeakerModal";
import { SettingsPanel } from "./components/settings/SettingsPanel";
import { SummaryPanel } from "./components/summary/SummaryPanel";
import { TranscriptPanel } from "./components/transcript/TranscriptPanel";
import { useAppSettings } from "./hooks/useAppSettings";
import { useMeetingWorkspace } from "./hooks/useMeetingWorkspace";
import { useMergedAndVoiceQa } from "./hooks/useMergedAndVoiceQa";
import { useSystemTheme } from "./hooks/useSystemTheme";
import { useViewport } from "./hooks/useViewport";
import type {
  DetailLevel,
  SaveBannerInfo,
  SingleQaSourceKind,
  SpeakerProfile,
} from "./types/meeting";
import { downloadMeetingArchive } from "./utils/clipboard";

function WorkbenchContent() {
  const { message } = AntdApp.useApp();
  const { isDesktopSplit, isCompact } = useViewport();
  const settings = useAppSettings();
  const ws = useMeetingWorkspace({ onAudioChannelsSync: settings.syncAudioChannels });
  const mergedQa = useMergedAndVoiceQa();

  const [navKey, setNavKey] = useState<NavKey>("workbench");
  const [editingSpeaker, setEditingSpeaker] = useState<SpeakerProfile | null>(null);
  const [editingSavedBanner, setEditingSavedBanner] = useState<SaveBannerInfo | null>(null);
  const [renamingSaved, setRenamingSaved] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [singleQaSourceKind, setSingleQaSourceKind] = useState<SingleQaSourceKind>("turns");
  const [micSwitching, setMicSwitching] = useState(false);
  const [loopbackSwitching, setLoopbackSwitching] = useState(false);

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

  const handleSwitchMode = async (mode: "light_cpu" | "gpu_large") => {
    try {
      await settings.switchRuntimeMode(mode);
      message.success(
        `已切换为：${
          mode === "gpu_large" ? "独立显卡大模型模式 (FunASR)" : "通用无独显模式 (sherpa-onnx)"
        }`,
      );
    } catch (err) {
      message.error((err as Error).message);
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

  const navItems = buildWorkbenchNavItems(isDesktopSplit);

  const handleMergeAndAsk = async (meetingIds: string[]) => {
    try {
      const ctx = await mergedQa.loadMergedContext(meetingIds);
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

  const transcriptView = (
    <TranscriptPanel
      turns={ws.turns}
      speakers={ws.speakers}
      onSelectSpeaker={setEditingSpeaker}
    />
  );

  const summaryView = (
    <SummaryPanel
      hasMeeting={Boolean(ws.currentMeetingId)}
      meetingTitle={ws.meetingTitle}
      isSummarizing={ws.isSummarizing}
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

  return (
    <div className="app-workbench">
      <TopControlBar
        meetingTitle={ws.meetingTitle}
        onMeetingTitleChange={ws.setMeetingTitle}
        onCommitTitle={ws.commitTitleChange}
        isRunning={ws.isRunning}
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
        onDownloadModels={() =>
          settings.triggerModelDownload().catch((e) => message.error((e as Error).message))
        }
        audioDevices={ws.audioDevices}
        meters={ws.meters}
        enableMic={enableMic}
        enableLoopback={enableLoopback}
        micSwitching={micSwitching}
        loopbackSwitching={loopbackSwitching}
        onToggleMic={handleToggleMic}
        onToggleLoopback={handleToggleLoopback}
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
                message.success("已删除会议记录");
              } catch (err) {
                message.error(`删除失败：${(err as Error).message}`);
                throw err;
              }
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
          />
        )}
        {navKey === "settings" && (
          <SettingsPanel
            config={settings.config}
            voiceprints={settings.voiceprints}
            summaryDetailLevel={detailLevel}
            modelsStatusNote={settings.modelsStatusNote}
            modelDownloading={settings.modelDownloading}
            onSaveLlm={settings.saveLlmProfile}
            onTestLlm={settings.testLlm}
            onRevealLlmKey={settings.revealLlmKey}
            onSwitchRuntimeMode={async (m) => {
              await settings.switchRuntimeMode(m);
            }}
            onUpdatePowerThreads={settings.updatePowerThreads}
            onDownloadModels={settings.triggerModelDownload}
            onSaveAsr={settings.saveAsrConfig}
            onUpdateSpeakerSettings={settings.updateSpeakerSettings}
            onEnrollVoiceprint={settings.enrollVoiceprint}
            onDeleteVoiceprint={settings.deleteVoiceprint}
          />
        )}
      </main>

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
    </div>
  );
}

export default function App() {
  const isDark = useSystemTheme();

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
        <WorkbenchContent />
      </AntdApp>
    </ConfigProvider>
  );
}
