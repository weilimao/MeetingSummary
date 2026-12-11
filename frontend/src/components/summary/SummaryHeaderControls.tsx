import { FileMarkdownOutlined, SettingOutlined, ThunderboltOutlined } from "@ant-design/icons";
import { Button, Popover, Select, Space, Switch, Tooltip } from "antd";
import { useEffect, useState } from "react";
import type { DetailLevelPreset } from "../../types/config";
import type { DetailLevel } from "../../types/meeting";
import { ConfirmGenerateSummaryModal } from "../modals/ConfirmGenerateSummaryModal";
import {
  DEFAULT_INCREMENTAL_INTERVAL_SECONDS,
  DEFAULT_INCREMENTAL_MIN_NEW_TURNS,
  IncrementalTriggerFields,
} from "../settings/IncrementalTriggerFields";

const DEFAULT_DETAIL_OPTIONS: DetailLevelPreset[] = [
  { code: "compact", label: "篇幅：精简概览" },
  { code: "standard", label: "篇幅：标准结构化" },
  { code: "detailed", label: "篇幅：详尽细节（推荐）" },
  { code: "exhaustive", label: "篇幅：深度全量（澄清长会）" },
];

interface SummaryHeaderControlsProps {
  hasMeeting: boolean;
  meetingTitle?: string;
  turnCount?: number;
  hasExistingFinal?: boolean;
  isSummarizing: boolean;
  enableIncrementalSummary: boolean;
  incrementalSwitching: boolean;
  summaryIntervalSeconds?: number;
  summaryMinNewTurns?: number;
  onToggleIncrementalSummary: (enabled: boolean) => void;
  onSaveIncrementalSettings?: (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => Promise<unknown>;
  detailLevel: DetailLevel;
  detailPresets: DetailLevelPreset[];
  onChangeDetailLevel: (level: DetailLevel) => void;
  onRunSummary: (incremental: boolean) => void;
}

export function SummaryHeaderControls({
  hasMeeting,
  meetingTitle,
  turnCount,
  hasExistingFinal = false,
  isSummarizing,
  enableIncrementalSummary,
  incrementalSwitching,
  summaryIntervalSeconds = DEFAULT_INCREMENTAL_INTERVAL_SECONDS,
  summaryMinNewTurns = DEFAULT_INCREMENTAL_MIN_NEW_TURNS,
  onToggleIncrementalSummary,
  onSaveIncrementalSettings,
  detailLevel,
  detailPresets,
  onChangeDetailLevel,
  onRunSummary,
}: SummaryHeaderControlsProps) {
  const [confirmFinalOpen, setConfirmFinalOpen] = useState(false);
  const [triggerPopoverOpen, setTriggerPopoverOpen] = useState(false);

  useEffect(() => {
    if (!hasMeeting || isSummarizing) {
      setConfirmFinalOpen(false);
    }
  }, [hasMeeting, isSummarizing]);

  const detailOptions = (detailPresets.length ? detailPresets : DEFAULT_DETAIL_OPTIONS).map(
    (item) => ({ label: item.label, value: item.code }),
  );
  const currentDetailLabel =
    detailOptions.find((item) => item.value === detailLevel)?.label || detailLevel;

  const handleConfirmFinal = () => {
    setConfirmFinalOpen(false);
    onRunSummary(false);
  };

  return (
    <div className="pane-header">
      <Space wrap size={8}>
        <Tooltip
          title={
            enableIncrementalSummary
              ? "对未总结的新增发言执行一次增量纪要"
              : "增量生成会议纪要开关已关闭，开启后可生成"
          }
        >
          <Button
            icon={<ThunderboltOutlined />}
            disabled={!enableIncrementalSummary || !hasMeeting || isSummarizing}
            onClick={() => onRunSummary(true)}
          >
            实时增量纪要
          </Button>
        </Tooltip>

        <Tooltip
          title={
            enableIncrementalSummary
              ? `增量生成会议纪要已开启：会中每满 ${summaryIntervalSeconds} 秒且新增满 ${summaryMinNewTurns} 条发言时自动增量生成（停止监听自动补全），点击可关闭`
              : "增量生成会议纪要已关闭：关闭后不再生成增量会议纪要，点击可开启"
          }
        >
          <Space size={6} style={{ paddingInline: 4 }}>
            <Switch
              size="small"
              checked={enableIncrementalSummary}
              loading={incrementalSwitching}
              onChange={onToggleIncrementalSummary}
              aria-label="增量生成会议纪要开关"
            />
            <span style={{ fontSize: 12, color: "var(--text-secondary)", userSelect: "none" }}>
              增量生成
            </span>
          </Space>
        </Tooltip>

        {onSaveIncrementalSettings && (
          <Popover
            trigger="click"
            placement="bottomLeft"
            open={triggerPopoverOpen}
            onOpenChange={setTriggerPopoverOpen}
            title="实时增量触发策略"
            content={
              <IncrementalTriggerFields
                compact
                intervalSeconds={summaryIntervalSeconds}
                minNewTurns={summaryMinNewTurns}
                onSave={async (payload) => {
                  await onSaveIncrementalSettings(payload);
                }}
                onSaved={() => setTriggerPopoverOpen(false)}
              />
            }
          >
            <Tooltip title={`增量触发条件：每满 ${summaryIntervalSeconds} 秒且新增 ${summaryMinNewTurns} 条`}>
              <Button
                size="small"
                type="text"
                icon={<SettingOutlined />}
                aria-label="增量触发设置"
              />
            </Tooltip>
          </Popover>
        )}

        <Button
          type="primary"
          icon={<FileMarkdownOutlined />}
          loading={isSummarizing}
          disabled={!hasMeeting || isSummarizing}
          onClick={() => setConfirmFinalOpen(true)}
        >
          生成完整纪要
        </Button>

        <Select
          style={{ minWidth: 195 }}
          value={detailLevel}
          options={detailOptions}
          onChange={(val) => onChangeDetailLevel(val as DetailLevel)}
          aria-label="纪要输出篇幅"
        />
      </Space>

      <ConfirmGenerateSummaryModal
        open={confirmFinalOpen}
        meetingTitle={meetingTitle}
        turnCount={turnCount}
        detailLabel={currentDetailLabel}
        hasExistingFinal={hasExistingFinal}
        onCancel={() => setConfirmFinalOpen(false)}
        onConfirm={handleConfirmFinal}
      />
    </div>
  );
}
