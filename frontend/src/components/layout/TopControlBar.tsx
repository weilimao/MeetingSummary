import {
  AudioMutedOutlined,
  AudioOutlined,
  CloseOutlined,
  DownloadOutlined,
  EditOutlined,
  EyeOutlined,
  PoweroffOutlined,
  SettingOutlined,
  SoundOutlined,
} from "@ant-design/icons";
import { Alert, Button, Input, Popover, Segmented, Select, Space, Switch, Tag, Tooltip } from "antd";
import type { DefaultOptionType } from "antd/es/select";
import { useMemo, useState } from "react";
import type { AudioMeterState } from "../../hooks/useMeetingWorkspace";
import type {
  AudioDevicePreferences,
  AudioDevicesListResponse,
  DownloadProgressInfo,
  GpuModelsStatus,
  LanguagePreset,
  LocalModelsStatus,
  RuntimeMode,
} from "../../types/config";
import type { AudioDevicesInfo, SaveBannerInfo } from "../../types/meeting";
import { computeRmsPercent } from "../../utils/format";
import { AudioDeviceFields } from "../settings/AudioDeviceFields";
import { ModelDownloadProgress } from "../settings/ModelDownloadProgress";

interface TopControlBarProps {
  meetingTitle: string;
  onMeetingTitleChange: (val: string) => void;
  onCommitTitle: (val: string) => void;
  isRunning: boolean;
  isStopping?: boolean;
  hasMeeting: boolean;
  onToggleListen: () => void;
  runtimeMode: RuntimeMode;
  onSwitchRuntimeMode: (mode: RuntimeMode) => void;
  language: string;
  languagePresets: LanguagePreset[];
  onChangeLanguage: (code: string) => void;
  models: LocalModelsStatus | null;
  modelAlertOverride: string;
  modelDownloading: boolean;
  modelProgress?: DownloadProgressInfo | null;
  onDownloadModels: () => void;
  gpuModels?: GpuModelsStatus | null;
  gpuModelAlertOverride?: string;
  gpuModelDownloading?: boolean;
  gpuModelProgress?: DownloadProgressInfo | null;
  onDownloadGpuModels?: () => void;
  onOpenGpuSetup?: () => void;
  audioDevices: AudioDevicesInfo;
  meters: AudioMeterState;
  enableMic: boolean;
  enableLoopback: boolean;
  micSwitching: boolean;
  loopbackSwitching: boolean;
  onToggleMic: (enabled: boolean) => void;
  onToggleLoopback: (enabled: boolean) => void;
  audioDevicePreferences?: AudioDevicePreferences;
  audioDevicesInfo?: AudioDevicesListResponse | null;
  audioDevicesLoading?: boolean;
  platform?: string;
  onRefreshAudioDevices?: () => Promise<AudioDevicesListResponse>;
  onSaveAudioDevicePreferences?: (patch: Partial<AudioDevicePreferences>) => Promise<void>;
  pipelineError: string;
  onDismissPipelineError: () => void;
  saveBanner: SaveBannerInfo | null;
  onDismissSaveBanner: () => void;
  onEditSavedTitle: (info: SaveBannerInfo) => void;
  onGoSummaryDetail: () => void;
  onGoHistory: () => void;
  onPreviewArchive: () => void;
  onExportArchive: () => void;
  onCloseMeeting?: () => void;
  isCompact: boolean;
}

export function TopControlBar(props: TopControlBarProps) {
  const {
    meetingTitle,
    onMeetingTitleChange,
    onCommitTitle,
    isRunning,
    isStopping = false,
    hasMeeting,
    onToggleListen,
    runtimeMode,
    onSwitchRuntimeMode,
    language,
    languagePresets,
    onChangeLanguage,
    models,
    modelAlertOverride,
    modelDownloading,
    modelProgress = null,
    onDownloadModels,
    gpuModels = null,
    gpuModelAlertOverride = "",
    gpuModelDownloading = false,
    gpuModelProgress = null,
    onDownloadGpuModels,
    onOpenGpuSetup,
    audioDevices,
    meters,
    enableMic,
    enableLoopback,
    micSwitching,
    loopbackSwitching,
    onToggleMic,
    onToggleLoopback,
    audioDevicePreferences,
    audioDevicesInfo = null,
    audioDevicesLoading = false,
    platform,
    onRefreshAudioDevices,
    onSaveAudioDevicePreferences,
    pipelineError,
    onDismissPipelineError,
    saveBanner,
    onDismissSaveBanner,
    onEditSavedTitle,
    onGoSummaryDetail,
    onGoHistory,
    onPreviewArchive,
    onExportArchive,
    onCloseMeeting,
    isCompact,
  } = props;

  const languageOptions = useMemo<DefaultOptionType[]>(() => {
    const mixed = languagePresets
      .filter((p) => p.mode !== "single")
      .map((p) => ({ label: p.label, value: p.code }));
    const single = languagePresets
      .filter((p) => p.mode === "single")
      .map((p) => ({ label: p.label, value: p.code }));
    const groups: DefaultOptionType[] = [];
    if (mixed.length) groups.push({ label: "混搭语言模式", options: mixed });
    if (single.length) groups.push({ label: "单语言模式", options: single });
    return groups;
  }, [languagePresets]);

  const missingModels =
    runtimeMode === "light_cpu" &&
    models !== null &&
    (!models.asr_ready || !models.speaker_ready || !models.vad_ready);

  const missingGpuModels =
    runtimeMode === "gpu_large" &&
    gpuModels !== null &&
    !gpuModels.all_ready;

  const [devicePopoverOpen, setDevicePopoverOpen] = useState(false);
  const [deviceSaving, setDeviceSaving] = useState(false);

  const micMissingWhileRunning = isRunning && enableMic && !audioDevices.local_mic;
  const loopbackMissingWhileRunning =
    isRunning && enableLoopback && !audioDevices.remote_loopback;
  const micPct = enableMic && isRunning && !micMissingWhileRunning ? computeRmsPercent(meters.localRms) : 0;
  const remPct =
    enableLoopback && isRunning && !loopbackMissingWhileRunning
      ? computeRmsPercent(meters.remoteRms)
      : 0;
  const micVoiced =
    enableMic && isRunning && !micMissingWhileRunning && meters.localRms >= (meters.threshold || 0.002);
  const remVoiced =
    enableLoopback &&
    isRunning &&
    !loopbackMissingWhileRunning &&
    meters.remoteRms >= (meters.threshold || 0.002);
  const bothMutedWhileRunning = isRunning && !enableMic && !enableLoopback;

  const loopbackTooltip = !enableLoopback
    ? "已关闭远端声音监听（不会采集或转写远端参会人声音）"
    : loopbackMissingWhileRunning
      ? "未检测到可用远端扬声器 / 耳机 Loopback 设备，请点击右侧「设备」切换或重新连接耳机"
      : audioDevices.remote_loopback
        ? audioDevices.remote_loopback_standby
          ? `远端活跃：${audioDevices.remote_loopback} ｜ 待命双端：${audioDevices.remote_loopback_standby}`
          : `远端扬声器：${audioDevices.remote_loopback}`
        : "远端声音已开启";

  const handleSaveDevicesFromPopover = async (patch: Partial<AudioDevicePreferences>) => {
    if (!onSaveAudioDevicePreferences) return;
    setDeviceSaving(true);
    try {
      await onSaveAudioDevicePreferences(patch);
    } finally {
      setDeviceSaving(false);
    }
  };

  return (
    <header className="top-control-bar">
      <div className="top-bar-main">
        <div className="top-bar-left">
          <div className="brand-cluster">
            <span className="brand-logo-mark" aria-hidden="true">
              <AudioOutlined />
            </span>
            <span className="brand-title-text">AI 会议笔记</span>
            <Tag color={isRunning ? "processing" : "default"}>
              {isRunning ? "监听中" : "已就绪"}
            </Tag>
          </div>

          <Input
            className="meeting-title-input"
            value={meetingTitle}
            placeholder="输入会议主题..."
            onChange={(e) => onMeetingTitleChange(e.target.value)}
            onBlur={(e) => onCommitTitle(e.target.value)}
            onPressEnter={(e) => onCommitTitle((e.target as HTMLInputElement).value)}
          />

          <Button
            type="primary"
            danger={isRunning}
            loading={isStopping}
            icon={isRunning ? <PoweroffOutlined /> : <AudioOutlined />}
            onClick={onToggleListen}
          >
            {isStopping ? "停止中..." : isRunning ? "停止监听" : "开始监听"}
          </Button>
        </div>

        <div className="top-bar-right">
          <Segmented
            size={isCompact ? "small" : "middle"}
            value={runtimeMode}
            onChange={(val) => onSwitchRuntimeMode(val as RuntimeMode)}
            options={[
              { label: isCompact ? "CPU 模式" : "通用无独显 (CPU)", value: "light_cpu" },
              { label: isCompact ? "GPU 模式" : "独显大模型 (GPU)", value: "gpu_large" },
            ]}
          />

          <Select
            className="lang-select"
            showSearch
            optionFilterProp="label"
            loading={languagePresets.length === 0}
            value={languageOptions.length > 0 ? language : undefined}
            options={languageOptions}
            onChange={onChangeLanguage}
            placeholder="识别语言加载中..."
            aria-label="识别语言"
          />

          <Space size={6}>
            <Tooltip title="预览完整 Markdown 归档">
              <Button
                icon={<EyeOutlined />}
                disabled={!hasMeeting}
                onClick={onPreviewArchive}
              >
                {isCompact ? "预览" : "预览全文"}
              </Button>
            </Tooltip>
            <Tooltip title="导出完整 Markdown 文件">
              <Button
                icon={<DownloadOutlined />}
                disabled={!hasMeeting}
                onClick={onExportArchive}
              >
                {isCompact ? "导出" : "导出 MD"}
              </Button>
            </Tooltip>
            {hasMeeting && !isRunning && onCloseMeeting && (
              <Tooltip title="退出当前会议内容展示，返回空白工作台">
                <Button icon={<CloseOutlined />} onClick={onCloseMeeting}>
                  退出查看
                </Button>
              </Tooltip>
            )}
          </Space>
        </div>
      </div>

      <div
        className={`audio-meter-strip ${onSaveAudioDevicePreferences ? "has-device-btn" : ""}`}
      >
        <div className={`meter-cell ${enableMic ? "" : "is-disabled"}`}>
          <Tooltip title={enableMic ? "点击关闭本地麦克风监听" : "点击开启本地麦克风监听"}>
            <Switch
              size="small"
              checked={enableMic}
              loading={micSwitching}
              onChange={onToggleMic}
              aria-label="本地麦克风监听开关"
            />
          </Tooltip>
          <Tooltip
            title={
              !enableMic
                ? "已关闭本地麦克风监听（不会采集或转写本人声音）"
                : micMissingWhileRunning
                  ? "未检测到可用本地麦克风设备，请点击右侧「设备」检查"
                  : audioDevices.local_mic
                    ? `麦克风：${audioDevices.local_mic}`
                    : "本地麦克风已开启"
            }
          >
            <span className="meter-cell-label">
              {enableMic ? <AudioOutlined /> : <AudioMutedOutlined />} 麦克风
            </span>
          </Tooltip>
          <div className="meter-track">
            <div
              className={`meter-fill ${micVoiced ? "voiced" : ""}`}
              style={{ width: `${micPct}%` }}
            />
          </div>
          <span
            className={`meter-cell-state ${micMissingWhileRunning ? "is-warning" : ""}`}
          >
            {!enableMic
              ? "已关闭"
              : micMissingWhileRunning
                ? "未检测到设备"
                : isRunning
                  ? "监听中"
                  : "已开启"}
          </span>
        </div>

        <div className={`meter-cell ${enableLoopback ? "" : "is-disabled"}`}>
          <Tooltip title={enableLoopback ? "点击关闭远端声音监听" : "点击开启远端声音监听"}>
            <Switch
              size="small"
              checked={enableLoopback}
              loading={loopbackSwitching}
              onChange={onToggleLoopback}
              aria-label="远端声音监听开关"
            />
          </Tooltip>
          <Tooltip title={loopbackTooltip}>
            <span className="meter-cell-label">
              <SoundOutlined /> 远端声音
            </span>
          </Tooltip>
          <div className="meter-track">
            <div
              className={`meter-fill ${remVoiced ? "voiced" : ""}`}
              style={{ width: `${remPct}%` }}
            />
          </div>
          <span
            className={`meter-cell-state ${loopbackMissingWhileRunning ? "is-warning" : ""}`}
          >
            {!enableLoopback
              ? "已关闭"
              : loopbackMissingWhileRunning
                ? "未检测到设备"
                : isRunning
                  ? "监听中"
                  : "已开启"}
          </span>
        </div>

        {onRefreshAudioDevices && onSaveAudioDevicePreferences && (
          <Popover
            trigger="click"
            placement="bottomRight"
            open={devicePopoverOpen}
            onOpenChange={(open) => {
              setDevicePopoverOpen(open);
              if (open) {
                onRefreshAudioDevices().catch(() => {});
              }
            }}
            content={
              <div style={{ width: 320, maxWidth: "82vw" }}>
                <AudioDeviceFields
                  compact
                  preferences={
                    audioDevicePreferences || { mic_device_name: "", loopback_device_name: "" }
                  }
                  devicesInfo={audioDevicesInfo}
                  loading={audioDevicesLoading}
                  saving={deviceSaving}
                  platform={platform}
                  onRefresh={() => {
                    onRefreshAudioDevices().catch(() => {});
                  }}
                  onChange={(patch) => {
                    handleSaveDevicesFromPopover(patch).catch(() => {});
                  }}
                />
              </div>
            }
          >
            <Tooltip title="选择麦克风 / 耳机远端声音设备">
              <Button
                size="small"
                type="text"
                icon={<SettingOutlined />}
                className="meter-device-btn"
                aria-label="选择音频设备"
              >
                {!isCompact ? "设备" : ""}
              </Button>
            </Tooltip>
          </Popover>
        )}
      </div>

      {bothMutedWhileRunning && (
        <Alert
          type="warning"
          showIcon
          title="本地麦克风与远端声音均已关闭，当前处于静音暂停状态；重新开启任一开关即可继续记录"
        />
      )}

      {!bothMutedWhileRunning && (loopbackMissingWhileRunning || micMissingWhileRunning) && (
        <Alert
          type="warning"
          showIcon
          title={
            loopbackMissingWhileRunning && micMissingWhileRunning
              ? "未检测到可用的麦克风与远端声音设备，请检查耳机连接或点击「设备」手动选择"
              : loopbackMissingWhileRunning
                ? "未检测到可用的远端声音设备，暂无法识别对方发言；请点击「设备」选择耳机/扬声器，重连后将自动恢复"
                : "未检测到可用的本地麦克风设备，暂无法识别本人发言；请点击「设备」检查"
          }
        />
      )}

      {missingModels && (
        <Alert
          type={modelDownloading ? "info" : "warning"}
          showIcon
          title={modelAlertOverride || "检测到本地离线语音模型尚未下载"}
          description={
            modelDownloading || modelProgress?.active ? (
              <ModelDownloadProgress
                downloading={modelDownloading}
                progress={modelProgress}
                fallbackText={modelAlertOverride}
                compact
              />
            ) : undefined
          }
          action={
            <Button
              size="small"
              loading={modelDownloading}
              onClick={onDownloadModels}
            >
              {modelDownloading ? "下载中..." : "一键下载模型"}
            </Button>
          }
        />
      )}

      {missingGpuModels && (
        <Alert
          type={gpuModelDownloading ? "info" : "warning"}
          showIcon
          title={gpuModelAlertOverride || "检测到独显大模型权重（Paraformer-zh / CAM++）尚未缓存"}
          description={
            gpuModelDownloading || gpuModelProgress?.active ? (
              <ModelDownloadProgress
                downloading={gpuModelDownloading}
                progress={gpuModelProgress}
                fallbackText={gpuModelAlertOverride}
                compact
              />
            ) : undefined
          }
          action={
            <Space size={6}>
              {onDownloadGpuModels && (
                <Button
                  size="small"
                  type="primary"
                  loading={gpuModelDownloading}
                  onClick={onDownloadGpuModels}
                >
                  一键下载独显模型
                </Button>
              )}
              {onOpenGpuSetup && (
                <Button size="small" onClick={onOpenGpuSetup}>
                  查看详情
                </Button>
              )}
            </Space>
          }
        />
      )}

      {pipelineError && (
        <Alert
          type="error"
          showIcon
          closable
          title={pipelineError}
          onClose={onDismissPipelineError}
        />
      )}

      {saveBanner && (
        <Alert
          type="success"
          showIcon
          closable
          title={
            saveBanner.autoNaming
              ? `已保存「${saveBanner.title}」（${saveBanner.turnCount} 条发言 · 增量纪要 ${saveBanner.incCount} 次 · 完整纪要 ${saveBanner.finCount} 次）· 正在由 AI 总结生成会议名称...`
              : `已保存「${saveBanner.title}」（${saveBanner.turnCount} 条发言 · 增量纪要 ${saveBanner.incCount} 次 · 完整纪要 ${saveBanner.finCount} 次）`
          }
          onClose={onDismissSaveBanner}
          action={
            <Space wrap size={6}>
              <Button
                size="small"
                icon={<EditOutlined />}
                onClick={() => onEditSavedTitle(saveBanner)}
              >
                编辑名称
              </Button>
              <Button size="small" type="primary" ghost onClick={onGoSummaryDetail}>
                总结详情
              </Button>
              <Button size="small" onClick={onGoHistory}>
                历史记录
              </Button>
            </Space>
          }
        />
      )}
    </header>
  );
}
