import { DeleteOutlined } from "@ant-design/icons";
import { Alert, Modal, Space, Tag, Typography } from "antd";
import type { MeetingListItem } from "../../types/meeting";

const PREVIEW_LIMIT = 8;

interface ConfirmBatchDeleteModalProps {
  open: boolean;
  meetings: MeetingListItem[];
  skippedLiveCount: number;
  confirmLoading: boolean;
  onCancel: () => void;
  onConfirm: () => Promise<void>;
}

export function ConfirmBatchDeleteModal({
  open,
  meetings,
  skippedLiveCount,
  confirmLoading,
  onCancel,
  onConfirm,
}: ConfirmBatchDeleteModalProps) {
  const previewItems = meetings.slice(0, PREVIEW_LIMIT);
  const extraCount = Math.max(0, meetings.length - PREVIEW_LIMIT);

  return (
    <Modal
      open={open}
      destroyOnHidden
      mask={{ closable: !confirmLoading }}
      closable={!confirmLoading}
      title={
        <Space size={8}>
          <DeleteOutlined style={{ color: "#ef4444" }} />
          <span>确认批量删除 {meetings.length} 场会议记录？</span>
        </Space>
      }
      okText={`确认删除 (${meetings.length} 场)`}
      cancelText="取消"
      okButtonProps={{ danger: true, loading: confirmLoading, disabled: meetings.length === 0 }}
      cancelButtonProps={{ disabled: confirmLoading }}
      onCancel={onCancel}
      onOk={onConfirm}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
        <Alert
          type="error"
          showIcon
          title={`即将永久删除所选 ${meetings.length} 场会议的数据库记录及本地 Markdown 归档文件，删除后不可恢复。`}
        />

        {skippedLiveCount > 0 && (
          <Alert
            type="warning"
            showIcon
            title={`勾选列表中包含 ${skippedLiveCount} 场正在监听中的会议，本次将自动跳过并保留。`}
          />
        )}

        <div
          style={{
            border: "1px solid var(--border-subtle)",
            borderRadius: 8,
            padding: "10px 12px",
            background: "var(--bg-subtle)",
            maxHeight: 220,
            overflowY: "auto",
          }}
        >
          <Typography.Text type="secondary" style={{ fontSize: 12, display: "block", marginBottom: 8 }}>
            待删除会议清单（共 {meetings.length} 场）：
          </Typography.Text>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            {previewItems.map((item) => (
              <div
                key={item.meeting_id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  fontSize: 13,
                }}
              >
                <span
                  style={{
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                    color: "var(--text-primary)",
                  }}
                >
                  • {item.title || "未命名会议"}
                </span>
                <Tag style={{ marginInlineEnd: 0, flexShrink: 0 }}>
                  {item.turn_count ?? 0} 条发言
                </Tag>
              </div>
            ))}
            {extraCount > 0 && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                ……其余还有 {extraCount} 场会议
              </Typography.Text>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
