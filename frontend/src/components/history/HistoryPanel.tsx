import {
  CalendarOutlined,
  ClearOutlined,
  DeleteOutlined,
  EyeOutlined,
  MessageOutlined,
  ReloadOutlined,
  SearchOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import {
  Button,
  Card,
  Checkbox,
  Empty,
  Input,
  Segmented,
  Select,
  Space,
  Tag,
  Tooltip,
  Typography,
} from "antd";
import { type ChangeEvent, useEffect, useMemo, useRef, useState } from "react";
import type {
  ImportMeetingsResponse,
  MeetingListItem,
  MergedSourceKind,
  PreferSummaryKind,
} from "../../types/meeting";
import { groupMeetingsByDate } from "../../utils/format";
import { ConfirmBatchDeleteModal } from "../modals/ConfirmBatchDeleteModal";
import { RenameMeetingModal } from "../modals/RenameMeetingModal";
import { ShareMeetingMcpModal } from "../modals/ShareMeetingMcpModal";
import { HistoryCard } from "./HistoryCard";

type HistoryFilterMode = "all" | "has_summary";

function isLiveMeeting(m: MeetingListItem): boolean {
  return m.is_actually_running !== undefined
    ? Boolean(m.is_actually_running)
    : m.status === "running";
}

interface HistoryPanelProps {
  meetings: MeetingListItem[];
  currentMeetingId: string | null;
  mergedLoading: boolean;
  preferKind: PreferSummaryKind;
  sourceOverrides: Record<string, MergedSourceKind>;
  onChangePreferKind: (kind: PreferSummaryKind) => void;
  onChangeSourceOverride: (meetingId: string, kind: MergedSourceKind) => void;
  onRefresh: () => void;
  onOpenSummary: (meetingId: string) => void;
  onOpenTranscript: (meetingId: string) => void;
  onCloseMeeting?: () => void;
  onExportMeeting: (meetingId: string, title: string) => void;
  onRenameMeeting: (meetingId: string, title: string) => Promise<void>;
  onDeleteMeeting: (meetingId: string) => Promise<void>;
  onDeleteMeetings?: (meetingIds: string[]) => Promise<{ deletedIds: string[]; failedCount: number }>;
  onPreviewMerged: (meetingIds: string[]) => void;
  onMergeAndAsk: (meetingIds: string[]) => void;
  onImportFiles: (files: Array<{ filename: string; content: string }>) => Promise<ImportMeetingsResponse>;
  onNotifySuccess?: (msg: string) => void;
  onNotifyError?: (msg: string) => void;
}

export function HistoryPanel({
  meetings,
  currentMeetingId,
  mergedLoading,
  preferKind,
  sourceOverrides,
  onChangePreferKind,
  onChangeSourceOverride,
  onRefresh,
  onOpenSummary,
  onOpenTranscript,
  onCloseMeeting,
  onExportMeeting,
  onRenameMeeting,
  onDeleteMeeting,
  onDeleteMeetings,
  onPreviewMerged,
  onMergeAndAsk,
  onImportFiles,
  onNotifySuccess,
  onNotifyError,
}: HistoryPanelProps) {
  const [editingMeeting, setEditingMeeting] = useState<MeetingListItem | null>(null);
  const [mcpTargetMeeting, setMcpTargetMeeting] = useState<MeetingListItem | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [batchDeleteOpen, setBatchDeleteOpen] = useState(false);
  const [batchDeleting, setBatchDeleting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [searchKeyword, setSearchKeyword] = useState("");
  const [filterMode, setFilterMode] = useState<HistoryFilterMode>("all");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const valid = new Set(meetings.map((m) => m.meeting_id));
    setSelectedIds((prev) => prev.filter((id) => valid.has(id)));
  }, [meetings]);

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);

  const filteredMeetings = useMemo(() => {
    const kw = searchKeyword.trim().toLowerCase();
    return meetings.filter((m) => {
      if (filterMode === "has_summary" && !m.has_final_summary && !m.has_incremental_summary) {
        return false;
      }
      if (kw) {
        const title = (m.title || "").toLowerCase();
        if (!title.includes(kw)) return false;
      }
      return true;
    });
  }, [meetings, filterMode, searchKeyword]);

  const visibleAllIds = useMemo(
    () => filteredMeetings.map((m) => m.meeting_id),
    [filteredMeetings],
  );

  const allVisibleSelected =
    visibleAllIds.length > 0 && visibleAllIds.every((id) => selectedSet.has(id));
  const someVisibleSelected =
    !allVisibleSelected && visibleAllIds.some((id) => selectedSet.has(id));

  const selectedMeetings = useMemo(
    () => meetings.filter((m) => selectedSet.has(m.meeting_id)),
    [meetings, selectedSet],
  );
  const deletableSelectedMeetings = useMemo(
    () => selectedMeetings.filter((m) => !isLiveMeeting(m)),
    [selectedMeetings],
  );
  const skippedLiveCount = selectedMeetings.length - deletableSelectedMeetings.length;

  const dateGroups = useMemo(() => groupMeetingsByDate(filteredMeetings), [filteredMeetings]);

  const handleToggleSelectAllVisible = () => {
    if (visibleAllIds.length === 0) return;
    const targetSet = new Set(visibleAllIds);
    setSelectedIds((prev) =>
      allVisibleSelected
        ? prev.filter((id) => !targetSet.has(id))
        : Array.from(new Set([...prev, ...visibleAllIds])),
    );
  };

  const toggleSelect = (meetingId: string, checked: boolean) => {
    setSelectedIds((prev) => {
      if (checked) {
        return prev.includes(meetingId) ? prev : [...prev, meetingId];
      }
      return prev.filter((id) => id !== meetingId);
    });
  };

  const handleConfirmRename = async (nextTitle: string) => {
    if (!editingMeeting) return;
    setRenaming(true);
    try {
      await onRenameMeeting(editingMeeting.meeting_id, nextTitle);
      setEditingMeeting(null);
    } finally {
      setRenaming(false);
    }
  };

  const handleDelete = async (meetingId: string) => {
    setDeletingId(meetingId);
    try {
      await onDeleteMeeting(meetingId);
    } finally {
      setDeletingId(null);
    }
  };

  const handleConfirmBatchDelete = async () => {
    const targetIds = deletableSelectedMeetings.map((m) => m.meeting_id);
    if (targetIds.length === 0) {
      setBatchDeleteOpen(false);
      return;
    }
    setBatchDeleting(true);
    try {
      let deletedSet: Set<string>;
      if (onDeleteMeetings) {
        const res = await onDeleteMeetings(targetIds);
        deletedSet = new Set(res.deletedIds);
      } else {
        const results = await Promise.allSettled(
          targetIds.map((id) => onDeleteMeeting(id).then(() => id)),
        );
        deletedSet = new Set(
          results
            .filter((r): r is PromiseFulfilledResult<string> => r.status === "fulfilled")
            .map((r) => r.value),
        );
      }
      setSelectedIds((prev) => prev.filter((id) => !deletedSet.has(id)));
      setBatchDeleteOpen(false);
    } finally {
      setBatchDeleting(false);
    }
  };

  const handleFileChange = async (e: ChangeEvent<HTMLInputElement>) => {
    const fileList = Array.from(e.target.files || []);
    e.target.value = "";
    if (fileList.length === 0) return;
    setImporting(true);
    try {
      const payload = await Promise.all(
        fileList.map(async (file) => ({
          filename: file.name,
          content:
            typeof file.text === "function"
              ? await file.text()
              : await new Response(file).text(),
        })),
      );
      const res = await onImportFiles(payload);
      const importedIds = (res.imported || []).map((item) => item.meeting_id);
      if (importedIds.length > 0) {
        setSelectedIds((prev) => Array.from(new Set([...importedIds, ...prev])));
      }
    } catch {
      // Errors are surfaced by parent toast handler.
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="page-scroll-container">
      <input
        ref={fileInputRef}
        type="file"
        accept=".md,.markdown,.txt,.json"
        multiple
        aria-label="选择导入会议文件"
        style={{ display: "none" }}
        onChange={handleFileChange}
      />
      <Card
        className="history-shell-card"
        title={
          <Space size={8}>
            <span>已保存会议记录</span>
            <span className="history-count-badge">共 {meetings.length} 场</span>
          </Space>
        }
        extra={
          <Space size={8}>
            <Tooltip title="导入他人导出的 .md 会议归档（支持一次多选）">
              <Button
                type="primary"
                ghost
                icon={<UploadOutlined />}
                loading={importing}
                onClick={() => fileInputRef.current?.click()}
              >
                导入会议
              </Button>
            </Tooltip>
            <Button icon={<ReloadOutlined />} onClick={onRefresh}>
              刷新
            </Button>
          </Space>
        }
      >
        <div className="history-toolbar">
          <div className="history-filter-row">
            <div className="history-filter-controls">
              <Input
                allowClear
                size="small"
                prefix={<SearchOutlined />}
                placeholder="搜索会议名称..."
                aria-label="搜索历史会议名称"
                className="history-search-input"
                value={searchKeyword}
                onChange={(e) => setSearchKeyword(e.target.value)}
              />
              <Segmented
                size="small"
                value={filterMode}
                onChange={(val) => setFilterMode(val as HistoryFilterMode)}
                options={[
                  { label: "全部", value: "all" },
                  { label: "含纪要", value: "has_summary" },
                ]}
              />
            </div>
            <Typography.Text type="secondary" className="history-tip-text">
              支持勾选多场会议合并提问（优先用纪要，未生成纪要时自动纳入逐字稿）；双纪要会议可独立指定来源。
            </Typography.Text>
          </div>

          <div
            className={`history-batch-bar ${selectedIds.length > 0 ? "has-selection" : ""}`}
          >
            <Space wrap size={8}>
              <Checkbox
                checked={allVisibleSelected}
                indeterminate={someVisibleSelected}
                disabled={visibleAllIds.length === 0}
                onChange={handleToggleSelectAllVisible}
              >
                全选
              </Checkbox>
              <Tag color={selectedIds.length > 0 ? "blue" : "default"} style={{ marginRight: 0 }}>
                已选 {selectedIds.length} 场
              </Tag>
              <Select
                size="small"
                value={preferKind}
                style={{ minWidth: 156 }}
                aria-label="合并默认纪要优先级"
                onChange={(val) => onChangePreferKind(val as PreferSummaryKind)}
                options={[
                  { label: "默认：优先完整纪要", value: "auto" },
                  { label: "默认：优先增量纪要", value: "prefer_incremental" },
                ]}
              />
            </Space>

            <Space wrap size={6}>
              <Button
                size="small"
                icon={<ClearOutlined />}
                disabled={selectedIds.length === 0}
                onClick={() => setSelectedIds([])}
              >
                清空
              </Button>
              <Button
                size="small"
                icon={<EyeOutlined />}
                disabled={selectedIds.length === 0}
                loading={mergedLoading}
                onClick={() => onPreviewMerged(selectedIds)}
              >
                合并预览
              </Button>
              <Button
                size="small"
                type="primary"
                icon={<MessageOutlined />}
                disabled={selectedIds.length === 0}
                loading={mergedLoading}
                onClick={() => onMergeAndAsk(selectedIds)}
              >
                合并纪要并提问
              </Button>
              <Tooltip
                title={
                  selectedIds.length > 0 && deletableSelectedMeetings.length === 0
                    ? "正在监听中的会议需先停止监听后再删除"
                    : "批量删除所选会议记录"
                }
              >
                <Button
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={deletableSelectedMeetings.length === 0 || batchDeleting}
                  loading={batchDeleting}
                  onClick={() => setBatchDeleteOpen(true)}
                >
                  {deletableSelectedMeetings.length > 0
                    ? `批量删除 (${deletableSelectedMeetings.length})`
                    : "批量删除"}
                </Button>
              </Tooltip>
            </Space>
          </div>
        </div>

        {meetings.length === 0 ? (
          <Empty description="暂无历史会议记录" />
        ) : filteredMeetings.length === 0 ? (
          <Empty description="没有符合筛选条件的会议记录" />
        ) : (
          <div className="history-groups">
            {dateGroups.map((group) => (
              <section key={group.dateKey} className="history-date-group">
                <div className="history-date-header">
                  <span className="history-date-label">
                    <CalendarOutlined />
                    <span>{group.label}</span>
                  </span>
                  <span className="history-date-line" aria-hidden="true" />
                  <span className="history-date-count">{group.items.length} 场</span>
                </div>
                <div className="history-grid">
                  {group.items.map((m) => (
                    <HistoryCard
                      key={m.meeting_id}
                      meeting={m}
                      isActive={m.meeting_id === currentMeetingId}
                      isSelected={selectedSet.has(m.meeting_id)}
                      isDeleting={deletingId === m.meeting_id}
                      preferKind={preferKind}
                      sourceOverride={sourceOverrides[m.meeting_id]}
                      onToggleSelect={toggleSelect}
                      onChangeSourceOverride={onChangeSourceOverride}
                      onOpenSummary={onOpenSummary}
                      onOpenTranscript={onOpenTranscript}
                      onCloseMeeting={onCloseMeeting}
                      onShareMcp={setMcpTargetMeeting}
                      onExportMeeting={onExportMeeting}
                      onEditTitle={setEditingMeeting}
                      onDeleteMeeting={handleDelete}
                    />
                  ))}
                </div>
              </section>
            ))}
          </div>
        )}
      </Card>

      <RenameMeetingModal
        open={Boolean(editingMeeting)}
        initialTitle={editingMeeting?.title || ""}
        confirmLoading={renaming}
        onCancel={() => setEditingMeeting(null)}
        onConfirm={handleConfirmRename}
      />

      <ConfirmBatchDeleteModal
        open={batchDeleteOpen}
        meetings={deletableSelectedMeetings}
        skippedLiveCount={skippedLiveCount}
        confirmLoading={batchDeleting}
        onCancel={() => {
          if (!batchDeleting) setBatchDeleteOpen(false);
        }}
        onConfirm={handleConfirmBatchDelete}
      />

      <ShareMeetingMcpModal
        open={Boolean(mcpTargetMeeting)}
        meeting={mcpTargetMeeting}
        onCancel={() => setMcpTargetMeeting(null)}
        onNotifySuccess={onNotifySuccess}
        onNotifyError={onNotifyError}
      />
    </div>
  );
}
