import { DeleteOutlined } from "@ant-design/icons";
import { Alert, Button, Popconfirm, Select, Space, Switch, Tag, Typography } from "antd";
import { useState } from "react";
import type { TurnAudioStorageController } from "../../hooks/useTurnAudioStorage";
import type { AudioBitratePreset } from "../../types/config";

interface TurnAudioStorageSectionProps {
  controller: TurnAudioStorageController;
  onNotifySuccess?: (msg: string) => void;
}

const DEFAULT_PRESET_OPTIONS: Array<{ value: AudioBitratePreset; label: string }> = [
  { value: "standard_32k", label: "标准清晰 32 kbps（约 13.8 MB/小时发言）" },
  { value: "compact_24k", label: "省空间 24 kbps（约 10.4 MB/小时发言）" },
];

const RETENTION_OPTIONS = [
  { value: 0, label: "永久保留（手动清理）" },
  { value: 7, label: "自动保留最近 7 天" },
  { value: 30, label: "自动保留最近 30 天" },
  { value: 90, label: "自动保留最近 90 天" },
];

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export function TurnAudioStorageSection({
  controller,
  onNotifySuccess,
}: TurnAudioStorageSectionProps) {
  const [feedback, setFeedback] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const data = controller.data;
  const enabled = Boolean(data?.enable_turn_audio);
  const preset: AudioBitratePreset = data?.audio_bitrate_preset || "standard_32k";
  const retentionDays = data?.audio_retention_days ?? 0;
  const stats = data?.stats;
  const presetOptions =
    data?.presets && data.presets.length > 0
      ? data.presets.map((item) => ({ value: item.code, label: item.label }))
      : DEFAULT_PRESET_OPTIONS;

  const handleUpdate = async (patch: {
    enable_turn_audio?: boolean;
    audio_bitrate_preset?: AudioBitratePreset;
    audio_retention_days?: number;
  }) => {
    setErrorMsg("");
    setFeedback("");
    try {
      await controller.update(patch);
      if (patch.enable_turn_audio !== undefined) {
        const msg = patch.enable_turn_audio
          ? "已开启逐字稿原声录音存储（仅对开启后的新发言生效）"
          : "已关闭逐字稿原声录音存储（新发言仅保留文字）";
        setFeedback(msg);
        onNotifySuccess?.(msg);
      } else {
        setFeedback("已保存录音存储策略。");
      }
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  const handleCleanup = async (payload: { older_than_days?: number; delete_all?: boolean }) => {
    setErrorMsg("");
    setFeedback("");
    try {
      const res = await controller.cleanup(payload);
      const base = `已清理 ${res.deleted_files} 条本地录音，释放 ${formatBytes(res.freed_bytes)}。`;
      const msg = res.skipped_active_meeting
        ? `${base}（当前正在监听的会议已自动跳过保护）`
        : base;
      setFeedback(msg);
      onNotifySuccess?.(msg);
    } catch (err) {
      setErrorMsg((err as Error).message);
    }
  };

  return (
    <div className="settings-audio-section">
      <Space orientation="vertical" size={10} style={{ width: "100%" }}>
        <Space size={8} wrap>
          <span className="settings-section-title" style={{ marginBottom: 0 }}>
            逐字稿原声录音存储
          </span>
          <Tag color={enabled ? "blue" : "default"}>{enabled ? "已开启" : "已关闭（默认）"}</Tag>
        </Space>

        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          仅保存 VAD 切分后的有效发言片段（MP3 单声道），不保存静音且不写入数据库主体，删除会议时同步清理。
        </Typography.Text>

        <div className="settings-switch-row">
          <Switch
            checked={enabled}
            loading={controller.saving}
            onChange={(checked) => handleUpdate({ enable_turn_audio: checked })}
            aria-label="保存逐字稿原声录音开关"
          />
          <span style={{ fontSize: 13 }}>
            {enabled ? "已开启：新发言将保存 MP3 原声供逐条播放" : "默认关闭：仅保存文字逐字稿，不占音频空间"}
          </span>
        </div>

        <div className="field-block">
          <span className="field-label">音质与码率档位</span>
          <Select
            value={preset}
            options={presetOptions}
            disabled={controller.saving}
            onChange={(val) => handleUpdate({ audio_bitrate_preset: val as AudioBitratePreset })}
            style={{ width: "100%" }}
            aria-label="录音码率档位"
          />
        </div>

        <div className="field-block">
          <span className="field-label">启动时自动保留策略</span>
          <Select
            value={retentionDays}
            options={RETENTION_OPTIONS}
            disabled={controller.saving}
            onChange={(val) => handleUpdate({ audio_retention_days: Number(val) })}
            style={{ width: "100%" }}
            aria-label="录音自动保留天数"
          />
        </div>

        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          当前本地原声占用：
          <strong>{formatBytes(stats?.total_bytes || 0)}</strong>（{stats?.file_count || 0} 条录音 /{" "}
          {stats?.meeting_count || 0} 场会议）
        </Typography.Text>

        <div className="settings-card-actions" style={{ marginTop: 0 }}>
          {retentionDays > 0 && (
            <Button
              size="small"
              icon={<DeleteOutlined />}
              loading={controller.cleaning}
              disabled={!stats || stats.file_count === 0}
              onClick={() => handleCleanup({ older_than_days: retentionDays })}
            >
              清理超过 {retentionDays} 天的录音
            </Button>
          )}
          <Popconfirm
            title="确认清空全部本地逐字稿录音？"
            description="仅删除本地 MP3 音频文件，所有文字逐字稿和 AI 纪要都会完整保留（正在监听中的会议会自动跳过）。"
            okText="确认清空"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => handleCleanup({ delete_all: true })}
          >
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              loading={controller.cleaning}
              disabled={!stats || stats.file_count === 0}
            >
              清空全部录音
            </Button>
          </Popconfirm>
        </div>

        {feedback && <Alert type="success" showIcon title={feedback} />}
        {errorMsg && <Alert type="error" showIcon title={errorMsg} />}
      </Space>
    </div>
  );
}
