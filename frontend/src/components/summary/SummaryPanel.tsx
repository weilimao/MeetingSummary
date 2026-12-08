import {
  AudioOutlined,
  CloseOutlined,
  CopyOutlined,
  DownOutlined,
  DownloadOutlined,
  EyeOutlined,
  FileMarkdownOutlined,
  SendOutlined,
  StopOutlined,
  ThunderboltOutlined,
  UpOutlined,
} from "@ant-design/icons";
import { Alert, Button, Empty, Input, Segmented, Select, Space, Tag, Tooltip } from "antd";
import { useEffect, useRef, useState } from "react";
import type { DetailLevelPreset } from "../../types/config";
import type {
  DetailLevel,
  MergedSourceKind,
  MergedSummaryPreviewResponse,
  MeetingSummary,
  SingleQaSourceKind,
  SummaryKind,
  SummaryViewMode,
} from "../../types/meeting";
import { copyRichMarkdown, copyText, downloadMarkdownBlob, sanitizeFilenamePart } from "../../utils/clipboard";
import { formatDateTime } from "../../utils/format";
import { MarkdownView } from "../common/MarkdownView";

interface SummaryPanelProps {
  hasMeeting: boolean;
  meetingTitle: string;
  isSummarizing: boolean;
  summaries: { final: MeetingSummary | null; incremental: MeetingSummary | null };
  activeSummaryTab: SummaryKind;
  onChangeSummaryTab: (kind: SummaryKind) => void;
  summaryViewMode: SummaryViewMode;
  onChangeViewMode: (mode: SummaryViewMode) => void;
  activeMarkdown: string;
  summaryProgress: string;
  detailLevel: DetailLevel;
  detailPresets: DetailLevelPreset[];
  onChangeDetailLevel: (level: DetailLevel) => void;
  onRunSummary: (incremental: boolean) => void;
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
  onNotifySuccess: (msg: string) => void;
  onNotifyInfo: (msg: string) => void;
  onNotifyError: (msg: string) => void;
}

const DEFAULT_DETAIL_OPTIONS: DetailLevelPreset[] = [
  { code: "compact", label: "篇幅：精简概览" },
  { code: "standard", label: "篇幅：标准结构化" },
  { code: "detailed", label: "篇幅：详尽细节（推荐）" },
  { code: "exhaustive", label: "篇幅：深度全量（澄清长会）" },
];

export function SummaryPanel(props: SummaryPanelProps) {
  const {
    hasMeeting,
    meetingTitle,
    isSummarizing,
    summaries,
    activeSummaryTab,
    onChangeSummaryTab,
    summaryViewMode,
    onChangeViewMode,
    activeMarkdown,
    summaryProgress,
    detailLevel,
    detailPresets,
    onChangeDetailLevel,
    onRunSummary,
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
    onNotifySuccess,
    onNotifyInfo,
    onNotifyError,
  } = props;

  const [question, setQuestion] = useState("");
  const [qaCollapsed, setQaCollapsed] = useState(false);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const qaBoxRef = useRef<HTMLDivElement | null>(null);

  const hasQaPanelContent = Boolean(mergedContext || qaAnswer || qaQuestion);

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
    if (qaBoxRef.current && qaQuestion && !qaCollapsed) {
      qaBoxRef.current.scrollTop = 0;
    }
  }, [qaQuestion, qaCollapsed]);

  useEffect(() => {
    const el = boxRef.current;
    if (!el || !isSummarizing) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) {
      el.scrollTop = el.scrollHeight;
    }
  }, [activeMarkdown, isSummarizing]);

  const activeObj = summaries[activeSummaryTab];
  const canOperateContent = Boolean(activeMarkdown.trim()) && !isSummarizing;
  const detailOptions = (detailPresets.length ? detailPresets : DEFAULT_DETAIL_OPTIONS).map(
    (item) => ({ label: item.label, value: item.code }),
  );

  const handleCopyMd = async () => {
    if (await copyText(activeMarkdown)) onNotifySuccess("已复制 Markdown 源码");
  };

  const handleCopyRich = async () => {
    if (await copyRichMarkdown(activeMarkdown)) onNotifySuccess("已复制富文本正文");
  };

  const handleExportCurrent = () => {
    if (!activeMarkdown.trim()) return;
    const title = sanitizeFilenamePart(meetingTitle, "会议纪要");
    const kind = activeSummaryTab === "incremental" ? "实时增量纪要" : "完整会议纪要";
    downloadMarkdownBlob(`${title}_${kind}.md`, activeMarkdown);
    onNotifySuccess("已导出当前纪要文件");
  };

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
    if (mergedContext) {
      const base = `跨会议联合问答：已合并 ${mergedContext.sources.length} 场内容`;
      if (qaQuestion) return `${base} · 提问：${qaQuestion}`;
      if (qaAnswer) return `${base} · 已有 AI 回答`;
      return base;
    }
    if (qaQuestion) return `提问：${qaQuestion}`;
    return "AI 回答已收起";
  })();

  return (
    <section className="pane-card" aria-label="AI 纪要与追问">
      <div className="pane-header">
        <Space wrap size={8}>
          <Button
            icon={<ThunderboltOutlined />}
            disabled={!hasMeeting || isSummarizing}
            onClick={() => onRunSummary(true)}
          >
            实时增量纪要
          </Button>
          <Button
            type="primary"
            icon={<FileMarkdownOutlined />}
            loading={isSummarizing}
            disabled={!hasMeeting || isSummarizing}
            onClick={() => onRunSummary(false)}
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
      </div>

      <div className="summary-subbar">
        <Segmented
          value={activeSummaryTab}
          onChange={(val) => onChangeSummaryTab(val as SummaryKind)}
          options={[
            {
              label: (
                <Space size={6}>
                  <span>完整会议纪要</span>
                  <Tag color={summaries.final?.content_markdown ? "success" : "default"}>
                    {summaries.final?.content_markdown ? "已生成" : "未生成"}
                  </Tag>
                </Space>
              ),
              value: "final",
            },
            {
              label: (
                <Space size={6}>
                  <span>实时增量纪要</span>
                  <Tag color={summaries.incremental?.content_markdown ? "success" : "default"}>
                    {summaries.incremental?.content_markdown ? "已生成" : "未生成"}
                  </Tag>
                </Space>
              ),
              value: "incremental",
            },
          ]}
        />

        <Space wrap size={6}>
          <Segmented
            size="small"
            value={summaryViewMode}
            onChange={(val) => onChangeViewMode(val as SummaryViewMode)}
            options={[
              { label: "渲染视图", value: "rendered" },
              { label: "源码", value: "raw" },
            ]}
          />
          <Button size="small" icon={<CopyOutlined />} disabled={!canOperateContent} onClick={handleCopyMd}>
            复制 MD
          </Button>
          <Button size="small" icon={<CopyOutlined />} disabled={!canOperateContent} onClick={handleCopyRich}>
            复制正文
          </Button>
          <Button size="small" icon={<DownloadOutlined />} disabled={!canOperateContent} onClick={handleExportCurrent}>
            导出本纪要
          </Button>
        </Space>
      </div>

      {summaryProgress && (
        <div style={{ padding: "8px 14px 0" }}>
          <Alert type="info" showIcon title={summaryProgress} />
        </div>
      )}

      {activeObj?.content_markdown && (
        <div className="summary-meta-strip">
          {activeSummaryTab === "incremental" ? "实时增量纪要" : "完整会议纪要"} ｜ 模型：
          {activeObj.model_used || "-"} ｜ 覆盖 {activeObj.turn_count_covered || 0} 条发言 ｜
          生成于 {formatDateTime(activeObj.created_at)}
        </div>
      )}

      <div className="pane-scroll" ref={boxRef}>
        {!activeMarkdown.trim() ? (
          <Empty
            description={
              activeSummaryTab === "incremental"
                ? "暂无实时增量纪要。可在开会过程中点击上方「实时增量纪要」随时查看阶段性进展。"
                : "暂无完整会议纪要。可点击上方「生成完整纪要」按章节输出详尽细节。"
            }
          />
        ) : (
          <MarkdownView markdown={activeMarkdown} viewMode={summaryViewMode} />
        )}
      </div>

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
        {!qaCollapsed && (qaAnswer || qaQuestion) && (
          <div className="qa-answer-box" ref={qaBoxRef}>
            <div className="qa-answer-head">
              <Space size={6} align="start" style={{ flex: 1, minWidth: 0 }}>
                <Tag color="blue" style={{ marginInlineEnd: 0, flexShrink: 0 }}>
                  {qaQuestion ? "提问" : "AI 回答"}
                </Tag>
                {qaQuestion && <span className="qa-question-text">{qaQuestion}</span>}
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
            {qaAnswer && <MarkdownView markdown={qaAnswer} viewMode="rendered" />}
          </div>
        )}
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
            placeholder={
              mergedContext
                ? "针对已合并的多场会议纪要提问..."
                : "向 AI 追问会议内容（例如：各角色的待办是什么？）"
            }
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
            提问
          </Button>
        </div>
      </div>
    </section>
  );
}
