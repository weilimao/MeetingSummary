import { SaveOutlined } from "@ant-design/icons";
import { Button, InputNumber } from "antd";
import { useEffect, useState } from "react";

export const DEFAULT_INCREMENTAL_INTERVAL_SECONDS = 90;
export const DEFAULT_INCREMENTAL_MIN_NEW_TURNS = 12;

export function clampIncrementalInterval(val: number | null | undefined): number {
  const num = typeof val === "number" && Number.isFinite(val) ? val : DEFAULT_INCREMENTAL_INTERVAL_SECONDS;
  return Math.min(3600, Math.max(15, Math.round(num)));
}

export function clampIncrementalMinTurns(val: number | null | undefined): number {
  const num = typeof val === "number" && Number.isFinite(val) ? val : DEFAULT_INCREMENTAL_MIN_NEW_TURNS;
  return Math.min(200, Math.max(1, Math.round(num)));
}

interface IncrementalTriggerFieldsProps {
  intervalSeconds: number;
  minNewTurns: number;
  onSave: (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => Promise<void>;
  compact?: boolean;
  onSaved?: (saved: { summary_interval_seconds: number; summary_min_new_turns: number }) => void;
}

export function IncrementalTriggerFields({
  intervalSeconds,
  minNewTurns,
  onSave,
  compact = false,
  onSaved,
}: IncrementalTriggerFieldsProps) {
  const [draftInterval, setDraftInterval] = useState(clampIncrementalInterval(intervalSeconds));
  const [draftMinTurns, setDraftMinTurns] = useState(clampIncrementalMinTurns(minNewTurns));
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    setDraftInterval(clampIncrementalInterval(intervalSeconds));
  }, [intervalSeconds]);

  useEffect(() => {
    setDraftMinTurns(clampIncrementalMinTurns(minNewTurns));
  }, [minNewTurns]);

  const handleSave = async () => {
    const nextInterval = clampIncrementalInterval(draftInterval);
    const nextMinTurns = clampIncrementalMinTurns(draftMinTurns);
    setDraftInterval(nextInterval);
    setDraftMinTurns(nextMinTurns);
    setSaving(true);
    setFeedback("");
    try {
      await onSave({
        summary_interval_seconds: nextInterval,
        summary_min_new_turns: nextMinTurns,
      });
      const msg = `已生效：满 ${nextMinTurns} 条且间隔 ${nextInterval} 秒时自动生成增量纪要`;
      setFeedback(msg);
      onSaved?.({
        summary_interval_seconds: nextInterval,
        summary_min_new_turns: nextMinTurns,
      });
    } catch (err) {
      setFeedback(`保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={compact ? { width: 280 } : undefined}>
      <div
        className="settings-form-grid"
        style={compact ? { gridTemplateColumns: "1fr", gap: 10 } : undefined}
      >
        <div className="field-block">
          <span className="field-label">最低新增发言条数（条）</span>
          <InputNumber
            aria-label="最低新增发言条数"
            style={{ width: "100%" }}
            min={1}
            max={200}
            step={1}
            value={draftMinTurns}
            onChange={(val) =>
              setDraftMinTurns(
                typeof val === "number" ? val : DEFAULT_INCREMENTAL_MIN_NEW_TURNS,
              )
            }
          />
          <span className="field-hint">
            范围 1~200，默认 12 条（仅会中定时生效；停止监听/手动点击不受限）
          </span>
        </div>

        <div className="field-block">
          <span className="field-label">最小触发间隔（秒）</span>
          <InputNumber
            aria-label="最小触发间隔"
            style={{ width: "100%" }}
            min={15}
            max={3600}
            step={15}
            value={draftInterval}
            onChange={(val) =>
              setDraftInterval(
                typeof val === "number" ? val : DEFAULT_INCREMENTAL_INTERVAL_SECONDS,
              )
            }
          />
          <span className="field-hint">范围 15~3600 秒，默认 90 秒（需与最低条数同时满足）</span>
        </div>
      </div>

      <div
        className={compact ? undefined : "settings-card-actions"}
        style={compact ? { marginTop: 10, display: "flex", justifyContent: "flex-end" } : undefined}
      >
        <Button
          type="primary"
          size={compact ? "small" : "middle"}
          icon={<SaveOutlined />}
          loading={saving}
          onClick={handleSave}
        >
          保存触发策略
        </Button>
      </div>

      {feedback && <div className="settings-feedback">{feedback}</div>}
    </div>
  );
}
