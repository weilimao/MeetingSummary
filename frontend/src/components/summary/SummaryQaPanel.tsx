import {
  AudioOutlined,
  CloseOutlined,
  DownOutlined,
  EyeOutlined,
  PlusOutlined,
  SendOutlined,
  StopOutlined,
  UpOutlined,
} from "@ant-design/icons";
import { Alert, Button, Input, Segmented, Select, Space, Tag, Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";
import type {
  MergedSourceKind,
  MergedSummaryPreviewResponse,
  MeetingSummary,
  QaConversationTurn,
  QaMode,
  SingleQaSourceKind,
} from "../../types/meeting";
import { MarkdownView } from "../common/MarkdownView";

interface SummaryQaPanelProps {
  hasMeeting: boolean;
  summaries: { final: MeetingSummary | null; incremental: MeetingSummary | null };
  qaMode: QaMode;
  onChangeQaMode: (mode: QaMode) => void;
  qaTurns: QaConversationTurn[];
  qaQuestion: string;
  qaAnswer: string;
  qaLoading: boolean;
  onClearQaAnswer: () => void;
  singleQaSourceKind: SingleQaSourceKind;
  onChangeSingleQaSourceKind: (kind: SingleQaSourceKind) => void;
  onAskQuestion: (q: string) => void;
  mergedContext: MergedSummaryPreviewResponse | null;
  onChangeMergedSourceKind: (meetingId: string, kind: MergedSourceKind) => void;
  onOpenMergedPreview: () => void;
  onClearMergedContext: () => void;
  voiceRecording: boolean;
  voiceTranscribing: boolean;
  voiceElapsedSec: number;
  onStartVoiceQa: () => Promise<void>;
  onStopVoiceQa: () => Promise<{ text: string; emptyReason: string }>;
  onCancelVoiceQa: () => Promise<void>;
  onNotifyInfo: (msg: string) => void;
  onNotifyError: (msg: string) => void;
}

export function SummaryQaPanel(props: SummaryQaPanelProps) {
  const {
    hasMeeting,
    summaries,
    qaMode,
    onChangeQaMode,
    qaTurns,
    qaQuestion,
    qaAnswer,
    qaLoading,
    onClearQaAnswer,
    singleQaSourceKind,
    onChangeSingleQaSourceKind,
    onAskQuestion,
    mergedContext,
    onChangeMergedSourceKind,
    onOpenMergedPreview,
    onClearMergedContext,
    voiceRecording,
    voiceTranscribing,
    voiceElapsedSec,
    onStartVoiceQa,
    onStopVoiceQa,
    onCancelVoiceQa,
    onNotifyInfo,
    onNotifyError,
  } = props;

  const [question, setQuestion] = useState("");
  const [qaCollapsed, setQaCollapsed] = useState(false);
  const qaBoxRef = useRef<HTMLDivElement | null>(null);
  const prevTurnCountRef = useRef<number>(0);

  const hasTurns = qaTurns.length > 0;
  const hasQaPanelContent = Boolean(mergedContext || hasTurns || qaAnswer || qaQuestion);
  const completedRounds = qaTurns.filter(
    (t) => t.status === "done" && Boolean(t.answer.trim()),
  ).length;

  useEffect(() => {
    if (!hasQaPanelContent) {
      setQaCollapsed(false);
    }
  }, [hasQaPanelContent]);

  useEffect(() => {
    if (mergedContext) {
      setQaCollapsed(false);
    }
  }, [mergedContext]);

  useEffect(() => {
    if (qaLoading) {
      setQaCollapsed(false);
    }
  }, [qaLoading]);

  useEffect(() => {
    const el = qaBoxRef.current;
    const prevCount = prevTurnCountRef.current;
    prevTurnCountRef.current = qaTurns.length;
    if (!el || qaCollapsed) return;
    if (qaMode === "followup" || qaTurns.length > 1) {
      const addedTurn = qaTurns.length !== prevCount;
      const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
      if (addedTurn || nearBottom) {
        el.scrollTop = el.scrollHeight;
      }
    } else if (qaQuestion) {
      el.scrollTop = 0;
    }
  }, [qaMode, qaTurns, qaQuestion, qaCollapsed]);

  const canAskQa = hasMeeting || Boolean(mergedContext);
  const hasAnySingleSummary = Boolean(
    summaries.final?.content_markdown || summaries.incremental?.content_markdown,
  );
  const singleSourceOptions = [
    { label: "提问依据：逐字稿", value: "turns" },
    ...(summaries.final?.content_markdown ? [{ label: "提问依据：完整纪要", value: "final" }] : []),
    ...(summaries.incremental?.content_markdown
      ? [{ label: "提问依据：增量纪要", value: "incremental" }]
      : []),
  ];

  const handleSendQa = () => {
    const trimmed = question.trim();
    if (!trimmed || !canAskQa || qaLoading) return;
    setQaCollapsed(false);
    onAskQuestion(trimmed);
    setQuestion("");
  };

  const handleVoiceToggle = async () => {
    if (!canAskQa || qaLoading || voiceTranscribing) return;
    if (!voiceRecording) {
      try {
        await onStartVoiceQa();
      } catch (err) {
        onNotifyError((err as Error).message);
      }
      return;
    }

    try {
      const res = await onStopVoiceQa();
      if (res.text) {
        setQaCollapsed(false);
        onAskQuestion(res.text);
        setQuestion("");
      } else {
        onNotifyInfo(res.emptyReason || "未识别到有效远程提问");
      }
    } catch (err) {
      onNotifyError((err as Error).message);
    }
  };

  const collapsedSummaryText = (() => {
    const turnPrefix =
      qaMode === "followup" && qaTurns.length > 0 ? `追问对话（${qaTurns.length} 轮）· ` : "";
    if (mergedContext) {
      const base = `跨会议联合问答：已合并 ${mergedContext.sources.length} 场内容`;
      if (qaQuestion) return `${base} · ${turnPrefix}提问：${qaQuestion}`;
      if (qaAnswer) return `${base} · 已有 AI 回答`;
      return base;
    }
    if (qaQuestion) return `${turnPrefix}提问：${qaQuestion}`;
    return "AI 回答已收起";
  })();

  const inputPlaceholder = (() => {
    if (mergedContext) {
      return qaMode === "followup" && hasTurns
        ? "结合上下文针对已合并会议继续追问..."
        : "针对已合并的多场会议纪要提问...";
    }
    if (qaMode === "followup") {
      return hasTurns
        ? "结合上一轮上下文继续追问（例如：那其中谁的优先级最高？）"
        : "开启多轮追问：先提第一个问题，后续可结合上下文接着问";
    }
    return "向 AI 提问会议内容（例如：各角色的待办是什么？）";
  })();

  const visibleTurns: QaConversationTurn[] = hasTurns
    ? qaTurns
    : qaAnswer || qaQuestion
      ? [
          {
            id: "legacy_single",
            question: qaQuestion,
            answer: qaAnswer,
            status: qaLoading ? "streaming" : "done",
          },
        ]
      : [];

  return (
    <div className="qa-composer">
      {hasQaPanelContent && qaCollapsed && (
        <div className="qa-collapsed-bar">
          <span className="qa-collapsed-summary" title={collapsedSummaryText}>
            {collapsedSummaryText}
          </span>
          <Space size={6} style={{ flexShrink: 0 }}>
            {qaLoading && (
              <Tag color="processing" style={{ marginInlineEnd: 0 }}>
                生成中
              </Tag>
            )}
            <Button size="small" icon={<UpOutlined />} onClick={() => setQaCollapsed(false)}>
              展开
            </Button>
          </Space>
        </div>
      )}

      {!qaCollapsed && mergedContext && (
        <Alert
          type="info"
          showIcon
          title={`跨会议联合问答：已合并 ${mergedContext.sources.length} 场内容${
            mergedContext.skipped.length > 0
              ? `（已跳过 ${mergedContext.skipped.length} 场空记录）`
              : ""
          }`}
          description={
            <Space wrap size={6} style={{ marginTop: 4 }}>
              {mergedContext.sources.map((src) => {
                const hasBothSummaries =
                  src.available_kinds?.includes("final") &&
                  src.available_kinds?.includes("incremental");
                return hasBothSummaries ? (
                  <Space key={src.meeting_id} size={4}>
                    <Tag color="blue" style={{ marginInlineEnd: 0 }}>
                      {src.title}
                    </Tag>
                    <Select
                      size="small"
                      value={src.summary_kind}
                      aria-label={`切换 ${src.title} 纪要来源`}
                      onChange={(val) =>
                        onChangeMergedSourceKind(src.meeting_id, val as MergedSourceKind)
                      }
                      options={[
                        { label: "完整纪要", value: "final" },
                        { label: "增量纪要", value: "incremental" },
                      ]}
                    />
                  </Space>
                ) : (
                  <Tag key={src.meeting_id} color="blue" style={{ marginInlineEnd: 0 }}>
                    {src.title}（{src.summary_label}）
                  </Tag>
                );
              })}
            </Space>
          }
          action={
            <Space size={4} wrap>
              <Button size="small" icon={<EyeOutlined />} onClick={onOpenMergedPreview}>
                查看合并
              </Button>
              <Button size="small" icon={<DownOutlined />} onClick={() => setQaCollapsed(true)}>
                收起
              </Button>
              <Button size="small" icon={<CloseOutlined />} onClick={onClearMergedContext}>
                退出
              </Button>
            </Space>
          }
        />
      )}

      {!qaCollapsed && visibleTurns.length > 0 && (
        <div className="qa-answer-box">
          <div className="qa-box-toolbar">
            <Space size={6} wrap>
              <Tag color={qaMode === "followup" ? "purple" : "blue"} style={{ marginInlineEnd: 0 }}>
                {qaMode === "followup" ? `追问对话 · ${visibleTurns.length} 轮` : "单次问答"}
              </Tag>
              {qaLoading && (
                <Tag color="processing" style={{ marginInlineEnd: 0 }}>
                  生成中
                </Tag>
              )}
            </Space>
            <Space size={4} style={{ flexShrink: 0 }}>
              {!mergedContext && (
                <Button
                  size="small"
                  type="text"
                  icon={<DownOutlined />}
                  onClick={() => setQaCollapsed(true)}
                >
                  收起
                </Button>
              )}
              <Button size="small" type="text" icon={<CloseOutlined />} onClick={onClearQaAnswer}>
                清空
              </Button>
            </Space>
          </div>

          <div className="qa-turns-list" ref={qaBoxRef}>
            {visibleTurns.map((turn, index) => (
              <div key={turn.id} className="qa-turn-item">
                {turn.question && (
                  <div className="qa-turn-question-row">
                    <Tag
                      color={index === 0 || qaMode === "single" ? "blue" : "purple"}
                      style={{ marginInlineEnd: 0, flexShrink: 0 }}
                    >
                      {qaMode === "followup" && index > 0 ? `追问 #${index + 1}` : "提问"}
                    </Tag>
                    <span className="qa-question-text">{turn.question}</span>
                    {turn.sourceLabel && (
                      <Tag style={{ marginInlineEnd: 0, flexShrink: 0 }}>{turn.sourceLabel}</Tag>
                    )}
                    {turn.status === "error" && (
                      <Tag color="error" style={{ marginInlineEnd: 0, flexShrink: 0 }}>
                        未计入上下文
                      </Tag>
                    )}
                  </div>
                )}
                {turn.answer && (
                  <div className="qa-turn-answer-body">
                    <MarkdownView markdown={turn.answer} viewMode="rendered" />
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="qa-mode-bar">
        <Space size={8} wrap>
          <Segmented
            size="small"
            value={qaMode}
            onChange={(val) => onChangeQaMode(val as QaMode)}
            options={[
              { label: "单次提问", value: "single" },
              { label: "追问模式", value: "followup" },
            ]}
          />
          {qaMode === "followup" && (
            <span className="qa-mode-hint">
              {completedRounds > 0
                ? `已保留 ${Math.min(completedRounds, 8)}/8 轮上下文，可直接接着问`
                : "结合前序问答上下文继续追问"}
            </span>
          )}
        </Space>
        {qaMode === "followup" && hasTurns && (
          <Button
            size="small"
            icon={<PlusOutlined />}
            disabled={qaLoading}
            onClick={onClearQaAnswer}
          >
            新对话
          </Button>
        )}
      </div>

      <div className="qa-input-bar" style={{ flexWrap: "wrap" }}>
        {!mergedContext && hasAnySingleSummary && (
          <Select
            size="small"
            style={{ minWidth: 148 }}
            value={singleQaSourceKind}
            aria-label="单场提问依据"
            onChange={(val) => onChangeSingleQaSourceKind(val as SingleQaSourceKind)}
            options={singleSourceOptions}
          />
        )}
        <Input
          style={{ flex: "1 1 200px" }}
          value={question}
          placeholder={inputPlaceholder}
          onChange={(e) => setQuestion(e.target.value)}
          onPressEnter={handleSendQa}
        />
        <Tooltip
          title={
            voiceRecording
              ? "点击停止录音并自动识别发送到 AI 提问"
              : "打开录音接收远程参会人提问，停止后自动识别并发送"
          }
        >
          <Button
            danger={voiceRecording}
            type={voiceRecording ? "primary" : "default"}
            icon={voiceRecording ? <StopOutlined /> : <AudioOutlined />}
            loading={voiceTranscribing}
            disabled={!canAskQa || qaLoading}
            onClick={handleVoiceToggle}
          >
            {voiceRecording
              ? `停止并提问 (${voiceElapsedSec}s)`
              : voiceTranscribing
                ? "识别中..."
                : "听远程提问"}
          </Button>
        </Tooltip>
        {voiceRecording && (
          <Button size="small" icon={<CloseOutlined />} onClick={() => onCancelVoiceQa()}>
            取消
          </Button>
        )}
        <Button
          type="primary"
          icon={<SendOutlined />}
          loading={qaLoading}
          disabled={!canAskQa || !question.trim() || voiceRecording || voiceTranscribing}
          onClick={handleSendQa}
        >
          {qaMode === "followup" && hasTurns ? "追问" : "提问"}
        </Button>
      </div>
    </div>
  );
}
