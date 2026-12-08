import {
  CheckSquareOutlined,
  ClearOutlined,
  DeleteOutlined,
  EditOutlined,
  ExportOutlined,
  EyeOutlined,
  FileTextOutlined,
  MessageOutlined,
  ProfileOutlined,
  ReloadOutlined,
  UploadOutlined,
} from "@ant-design/icons";
import {
  Button,
  Card,
  Checkbox,
  Empty,
  Popconfirm,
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
import { formatDateTime } from "../../utils/format";
import { RenameMeetingModal } from "../modals/RenameMeetingModal";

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
  onExportMeeting: (meetingId: string, title: string) => void;
  onRenameMeeting: (meetingId: string, title: string) => Promise<void>;
  onDeleteMeeting: (meetingId: string) => Promise<void>;
  onPreviewMerged: (meetingIds: string[]) => void;
  onMergeAndAsk: (meetingIds: string[]) => void;
  onImportFiles: (files: Array<{ filename: string; content: string }>) => Promise<ImportMeetingsResponse>;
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
  onExportMeeting,
  onRenameMeeting,
  onDeleteMeeting,
  onPreviewMerged,
  onMergeAndAsk,
  onImportFiles,
}: HistoryPanelProps) {
  const [editingMeeting, setEditingMeeting] = useState<MeetingListItem | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const valid = new Set(meetings.map((m) => m.meeting_id));
    setSelectedIds((prev) => prev.filter((id) => valid.has(id)));
  }, [meetings]);

  const selectedSet = useMemo(() => new Set(selectedIds), [selectedIds]);
  const summarizedIds = useMemo(
    () =>
      meetings
        .filter((m) => m.has_final_summary || m.has_incremental_summary || (m.turn_count ?? 0) > 0)
        .map((m) => m.meeting_id),
    [meetings],
  );

  const toggleSelect = (meetingId: string, checked: boolean) => {
    setSelectedIds((prev) => {
      if (checked) {
        return prev.includes(meetingId) ? prev : [...prev, meetingId];
      }
      return prev.filter((id) => id !== meetingId);
    });
  };

  const openRenameDialog = (item: MeetingListItem) => {
    setEditingMeeting(item);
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
        title="已保存会议记录"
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
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 8,
            marginBottom: 14,
          }}
        >
          <Typography.Paragraph type="secondary" style={{ marginBottom: 0, fontSize: 12 }}>
            支持勾选多场会议合并提问（优先用纪要，未生成纪要时自动纳入逐字稿）；双纪要会议可独立指定来源。
          </Typography.Paragraph>
          <Space wrap size={6}>
            <Tag color={selectedIds.length > 0 ? "blue" : "default"}>
              已选 {selectedIds.length} 场
            </Tag>
            <Select
              size="small"
              value={preferKind}
              style={{ minWidth: 152 }}
              aria-label="合并默认纪要优先级"
              onChange={(val) => onChangePreferKind(val as PreferSummaryKind)}
              options={[
                { label: "默认：优先完整纪要", value: "auto" },
                { label: "默认：优先增量纪要", value: "prefer_incremental" },
              ]}
            />
            <Button
              size="small"
              icon={<CheckSquareOutlined />}
              disabled={summarizedIds.length === 0}
              onClick={() => setSelectedIds(summarizedIds)}
            >
              全选有内容
            </Button>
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
          </Space>
        </div>

        {meetings.length === 0 ? (
          <Empty description="暂无历史会议记录" />
        ) : (
          <div className="history-grid">
            {meetings.map((m) => {
              const isLive =
                m.is_actually_running !== undefined
                  ? Boolean(m.is_actually_running)
                  : m.status === "running";
              const isActive = m.meeting_id === currentMeetingId;
              const timeText = m.ended_at
                ? `${formatDateTime(m.started_at)} ~ ${formatDateTime(m.ended_at)}`
                : `开始于 ${formatDateTime(m.started_at)}`;

              return (
                <Card
                  key={m.meeting_id}
                  size="small"
                  hoverable
                  className={isActive ? "history-card-active" : undefined}
                  title={
                    <Space size={6} style={{ maxWidth: "100%" }}>
                      <Checkbox
                        checked={selectedSet.has(m.meeting_id)}
                        aria-label={`选择合并 ${m.title || m.meeting_id}`}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => toggleSelect(m.meeting_id, e.target.checked)}
                      />
                      <span
                        style={{
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          whiteSpace: "nowrap",
                        }}
                      >
                        {m.title || "未命名会议"}
                      </span>
                      <Tooltip title="编辑会议名称">
                        <Button
                          type="text"
                          size="small"
                          icon={<EditOutlined />}
                          aria-label={`编辑名称 ${m.title || m.meeting_id}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            openRenameDialog(m);
                          }}
                        />
                      </Tooltip>
                    </Space>
                  }
                  extra={
                    <Tag color={isLive ? "processing" : "default"}>
                      {isLive ? "监听中" : "已保存"}
                    </Tag>
                  }
                >
                  <Typography.Text
                    type="secondary"
                    style={{ display: "block", fontSize: 12, marginBottom: 10 }}
                  >
                    {timeText}
                  </Typography.Text>

                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      flexWrap: "wrap",
                      gap: 8,
                    }}
                  >
                    <Space size={4} wrap>
                      <Tag>{m.turn_count ?? 0} 条发言</Tag>
                      {m.has_final_summary && <Tag color="blue">含完整纪要</Tag>}
                      {m.has_incremental_summary && (
                        <Tag color="green">
                          增量纪要({m.incremental_summary_count ?? 1})
                        </Tag>
                      )}
                      {m.has_final_summary && m.has_incremental_summary && (
                        <Select
                          size="small"
                          value={
                            sourceOverrides[m.meeting_id] ||
                            (preferKind === "prefer_incremental" ? "incremental" : "final")
                          }
                          aria-label={`指定 ${m.title || m.meeting_id} 合并来源`}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(val) =>
                            onChangeSourceOverride(m.meeting_id, val as MergedSourceKind)
                          }
                          options={[
                            { label: "合并用：完整纪要", value: "final" },
                            { label: "合并用：增量纪要", value: "incremental" },
                          ]}
                        />
                      )}
                    </Space>

                    <Space size={6} wrap>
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
                      <Button
                        size="small"
                        icon={<ExportOutlined />}
                        onClick={() => onExportMeeting(m.meeting_id, m.title)}
                      >
                        导出
                      </Button>
                      <Popconfirm
                        title="确认删除该会议记录？"
                        description="将同步移除本地数据库记录及导出归档文件，删除后不可恢复。"
                        okText="确认删除"
                        cancelText="取消"
                        okButtonProps={{ danger: true, loading: deletingId === m.meeting_id }}
                        disabled={isLive}
                        onConfirm={() => handleDelete(m.meeting_id)}
                      >
                        <Button
                          size="small"
                          danger
                          icon={<DeleteOutlined />}
                          disabled={isLive}
                          loading={deletingId === m.meeting_id}
                          title={isLive ? "正在监听中的会议不可删除" : "删除会议记录"}
                          aria-label={`删除 ${m.title || m.meeting_id}`}
                        >
                          删除
                        </Button>
                      </Popconfirm>
                    </Space>
                  </div>
                </Card>
              );
            })}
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
    </div>
  );
}
