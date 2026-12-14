import {
  ClockCircleOutlined,
  CloseOutlined,
  DeleteOutlined,
  EditOutlined,
  ExportOutlined,
  FileTextOutlined,
  ProfileOutlined,
  RobotOutlined,
} from "@ant-design/icons";
import { Button, Checkbox, Popconfirm, Select, Tooltip } from "antd";
import type { MeetingListItem, MergedSourceKind, PreferSummaryKind } from "../../types/meeting";
import { formatDurationLabel, formatMeetingTimeRange } from "../../utils/format";

interface HistoryCardProps {
  meeting: MeetingListItem;
  isActive: boolean;
  isSelected: boolean;
  isDeleting: boolean;
  preferKind: PreferSummaryKind;
  sourceOverride?: MergedSourceKind;
  onToggleSelect: (meetingId: string, checked: boolean) => void;
  onChangeSourceOverride: (meetingId: string, kind: MergedSourceKind) => void;
  onOpenSummary: (meetingId: string) => void;
  onOpenTranscript: (meetingId: string) => void;
  onCloseMeeting?: () => void;
  onShareMcp?: (meeting: MeetingListItem) => void;
  onExportMeeting: (meetingId: string, title: string) => void;
  onEditTitle: (meeting: MeetingListItem) => void;
  onDeleteMeeting: (meetingId: string) => void;
}

export function HistoryCard({
  meeting: m,
  isActive,
  isSelected,
  isDeleting,
  preferKind,
  sourceOverride,
  onToggleSelect,
  onChangeSourceOverride,
  onOpenSummary,
  onOpenTranscript,
  onCloseMeeting,
  onShareMcp,
  onExportMeeting,
  onEditTitle,
  onDeleteMeeting,
}: HistoryCardProps) {
  const isLive =
    m.is_actually_running !== undefined
      ? Boolean(m.is_actually_running)
      : m.status === "running";
  const displayTitle = m.title || "未命名会议";
  const timeRange = formatMeetingTimeRange(m.started_at, m.ended_at);
  const durationLabel = formatDurationLabel(m.started_at, m.ended_at);
  const turnCount = m.turn_count ?? 0;
  const hasDualSummaries = m.has_final_summary && m.has_incremental_summary;
  const hasAnyContent = m.has_final_summary || m.has_incremental_summary || turnCount > 0;

  return (
    <article
      className={[
        "history-card",
        isActive ? "history-card-active" : "",
        isSelected ? "history-card-selected" : "",
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <header className="history-card-head">
        <div className="history-card-title-wrap">
          <Checkbox
            checked={isSelected}
            aria-label={`选择合并 ${displayTitle}`}
            onClick={(e) => e.stopPropagation()}
            onChange={(e) => onToggleSelect(m.meeting_id, e.target.checked)}
          />
          <Tooltip title={displayTitle} placement="topLeft">
            <span className="history-card-title">{displayTitle}</span>
          </Tooltip>
          <Tooltip title="编辑会议名称">
            <Button
              type="text"
              size="small"
              className="history-edit-btn"
              icon={<EditOutlined />}
              aria-label={`编辑名称 ${displayTitle}`}
              onClick={(e) => {
                e.stopPropagation();
                onEditTitle(m);
              }}
            />
          </Tooltip>
        </div>

        <div className="history-card-status-group">
          {isActive && <span className="history-viewing-pill">正在查看</span>}
          <span className={`history-status-pill ${isLive ? "is-live" : "is-saved"}`}>
            <span className="history-status-dot" aria-hidden="true" />
            {isLive ? "监听中" : "已保存"}
          </span>
        </div>
      </header>

      <div className="history-card-meta">
        <span className="history-meta-time">
          <ClockCircleOutlined />
          <span>{timeRange}</span>
        </span>
        <div className="history-meta-pills">
          {durationLabel && <span className="history-meta-pill">{durationLabel}</span>}
          <span className="history-meta-pill">{turnCount} 条发言</span>
        </div>
      </div>

      <div className="history-card-capabilities">
        <div className="history-badge-list">
          {m.has_final_summary && <span className="history-badge is-final">含完整纪要</span>}
          {m.has_incremental_summary && (
            <span className="history-badge is-inc">
              增量纪要({m.incremental_summary_count ?? 1})
            </span>
          )}
          {!hasAnyContent && <span className="history-badge is-empty">暂无内容</span>}
        </div>

        {hasDualSummaries && (
          <Select
            size="small"
            className="history-source-select"
            value={
              sourceOverride || (preferKind === "prefer_incremental" ? "incremental" : "final")
            }
            aria-label={`指定 ${displayTitle} 合并来源`}
            onClick={(e) => e.stopPropagation()}
            onChange={(val) => onChangeSourceOverride(m.meeting_id, val as MergedSourceKind)}
            options={[
              { label: "合并用：完整纪要", value: "final" },
              { label: "合并用：增量纪要", value: "incremental" },
            ]}
          />
        )}
      </div>

      <footer className="history-card-footer">
        <div className="history-card-actions-main">
          <Button
            size="small"
            type="primary"
            ghost
            icon={<ProfileOutlined />}
            onClick={() => onOpenSummary(m.meeting_id)}
          >
            总结详情
          </Button>
          <Button
            size="small"
            icon={<FileTextOutlined />}
            onClick={() => onOpenTranscript(m.meeting_id)}
          >
            逐字稿
          </Button>
          {isActive && !isLive && onCloseMeeting && (
            <Button size="small" icon={<CloseOutlined />} onClick={onCloseMeeting}>
              退出查看
            </Button>
          )}
        </div>

        <div className="history-card-actions-util">
          <Tooltip title="通过 MCP 将本次会议告诉 AI">
            <Button
              size="small"
              icon={<RobotOutlined />}
              onClick={() => onShareMcp?.(m)}
            >
              告诉 AI
            </Button>
          </Tooltip>
          <Tooltip title="导出完整 Markdown">
            <Button
              size="small"
              icon={<ExportOutlined />}
              onClick={() => onExportMeeting(m.meeting_id, m.title)}
            >
              导出
            </Button>
          </Tooltip>
          <Popconfirm
            title="确认删除该会议记录？"
            description="将同步移除本地数据库记录及导出归档文件，删除后不可恢复。"
            okText="确认删除"
            cancelText="取消"
            okButtonProps={{ danger: true, loading: isDeleting }}
            disabled={isLive}
            onConfirm={() => onDeleteMeeting(m.meeting_id)}
          >
            <Button
              size="small"
              danger
              type="text"
              icon={<DeleteOutlined />}
              disabled={isLive}
              loading={isDeleting}
              title={isLive ? "正在监听中的会议不可删除" : "删除会议记录"}
              aria-label={`删除 ${displayTitle}`}
            >
              删除
            </Button>
          </Popconfirm>
        </div>
      </footer>
    </article>
  );
}
