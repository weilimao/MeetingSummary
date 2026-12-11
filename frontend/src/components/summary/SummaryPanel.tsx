import { CopyOutlined, DownloadOutlined } from "@ant-design/icons";
import { Alert, Button, Empty, Segmented, Space, Tag } from "antd";
import { useEffect, useRef } from "react";
import type { DetailLevelPreset } from "../../types/config";
import type {
  DetailLevel,
  MergedSourceKind,
  MergedSummaryPreviewResponse,
  MeetingSummary,
  QaConversationTurn,
  QaMode,
  SingleQaSourceKind,
  SummaryKind,
  SummaryViewMode,
} from "../../types/meeting";
import { copyRichMarkdown, copyText, downloadMarkdownBlob, sanitizeFilenamePart } from "../../utils/clipboard";
import { formatDateTime } from "../../utils/format";
import { MarkdownView } from "../common/MarkdownView";
import { SummaryHeaderControls } from "./SummaryHeaderControls";
import { SummaryQaPanel } from "./SummaryQaPanel";

interface SummaryPanelProps {
  hasMeeting: boolean;
  meetingTitle: string;
  turnCount?: number;
  isSummarizing: boolean;
  enableIncrementalSummary?: boolean;
  incrementalSwitching?: boolean;
  summaryIntervalSeconds?: number;
  summaryMinNewTurns?: number;
  onToggleIncrementalSummary?: (enabled: boolean) => void;
  onSaveIncrementalSettings?: (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => Promise<unknown>;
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
  onNotifySuccess: (msg: string) => void;
  onNotifyInfo: (msg: string) => void;
  onNotifyError: (msg: string) => void;
}

export function SummaryPanel(props: SummaryPanelProps) {
  const {
    hasMeeting,
    meetingTitle,
    turnCount,
    isSummarizing,
    enableIncrementalSummary = true,
    incrementalSwitching = false,
    summaryIntervalSeconds,
    summaryMinNewTurns,
    onToggleIncrementalSummary = () => {},
    onSaveIncrementalSettings,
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
    onNotifySuccess,
    onNotifyInfo,
    onNotifyError,
  } = props;

  const boxRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = boxRef.current;
    if (!el || !isSummarizing) return;
    if (el.scrollHeight - el.scrollTop - el.clientHeight < 80) {
      el.scrollTop = el.scrollHeight;
    }
  }, [activeMarkdown, isSummarizing]);

  const activeObj = summaries[activeSummaryTab];
  const canOperateContent = Boolean(activeMarkdown.trim()) && !isSummarizing;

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

  return (
    <section className="pane-card" aria-label="AI 纪要与追问">
      <SummaryHeaderControls
        hasMeeting={hasMeeting}
        meetingTitle={meetingTitle}
        turnCount={turnCount}
        hasExistingFinal={Boolean(summaries.final?.content_markdown)}
        isSummarizing={isSummarizing}
        enableIncrementalSummary={enableIncrementalSummary}
        incrementalSwitching={incrementalSwitching}
        summaryIntervalSeconds={summaryIntervalSeconds}
        summaryMinNewTurns={summaryMinNewTurns}
        onToggleIncrementalSummary={onToggleIncrementalSummary}
        onSaveIncrementalSettings={onSaveIncrementalSettings}
        detailLevel={detailLevel}
        detailPresets={detailPresets}
        onChangeDetailLevel={onChangeDetailLevel}
        onRunSummary={onRunSummary}
      />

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
                ? enableIncrementalSummary
                  ? "暂无实时增量纪要。可在开会过程中点击上方「实时增量纪要」随时查看阶段性进展，或结束监听时自动完成最后一次增量生成。"
                  : "已关闭增量生成会议纪要开关。如需生成可开启上方「增量生成」开关，或直接点击「生成完整纪要」。"
                : "暂无完整会议纪要。可点击上方「生成完整纪要」按章节输出详尽细节。"
            }
          />
        ) : (
          <MarkdownView markdown={activeMarkdown} viewMode={summaryViewMode} />
        )}
      </div>

      <SummaryQaPanel
        hasMeeting={hasMeeting}
        summaries={summaries}
        qaMode={qaMode}
        onChangeQaMode={onChangeQaMode}
        qaTurns={qaTurns}
        qaQuestion={qaQuestion}
        qaAnswer={qaAnswer}
        qaLoading={qaLoading}
        onClearQaAnswer={onClearQaAnswer}
        singleQaSourceKind={singleQaSourceKind}
        onChangeSingleQaSourceKind={onChangeSingleQaSourceKind}
        onAskQuestion={onAskQuestion}
        mergedContext={mergedContext}
        onChangeMergedSourceKind={onChangeMergedSourceKind}
        onOpenMergedPreview={onOpenMergedPreview}
        onClearMergedContext={onClearMergedContext}
        voiceRecording={voiceRecording}
        voiceTranscribing={voiceTranscribing}
        voiceElapsedSec={voiceElapsedSec}
        onStartVoiceQa={onStartVoiceQa}
        onStopVoiceQa={onStopVoiceQa}
        onCancelVoiceQa={onCancelVoiceQa}
        onNotifyInfo={onNotifyInfo}
        onNotifyError={onNotifyError}
      />
    </section>
  );
}
