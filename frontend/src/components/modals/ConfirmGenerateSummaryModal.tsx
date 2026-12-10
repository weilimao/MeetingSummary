import { FileMarkdownOutlined } from "@ant-design/icons";
import { Alert, Descriptions, Modal, Space } from "antd";

interface ConfirmGenerateSummaryModalProps {
  open: boolean;
  meetingTitle?: string;
  turnCount?: number;
  detailLabel: string;
  hasExistingFinal: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function ConfirmGenerateSummaryModal({
  open,
  meetingTitle,
  turnCount,
  detailLabel,
  hasExistingFinal,
  onCancel,
  onConfirm,
}: ConfirmGenerateSummaryModalProps) {
  return (
    <Modal
      open={open}
      destroyOnHidden
      title={
        <Space size={8}>
          <FileMarkdownOutlined style={{ color: "var(--brand)" }} />
          <span>确认生成完整会议纪要？</span>
        </Space>
      }
      okText={hasExistingFinal ? "确认覆盖并重新生成" : "确认生成"}
      cancelText="取消"
      onCancel={onCancel}
      onOk={onConfirm}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 8 }}>
        <Alert
          type={hasExistingFinal ? "warning" : "info"}
          showIcon
          title={
            hasExistingFinal
              ? "当前会议已存在「完整会议纪要」，重新生成将覆盖现有完整纪要内容且不可撤销。"
              : "将基于当前会议全部逐字稿按章节流式生成完整纪要，长会议耗时较长并会消耗较多大模型 Token。"
          }
        />

        <Descriptions size="small" column={1} bordered>
          <Descriptions.Item label="当前会议">
            {meetingTitle?.trim() || "未命名会议"}
          </Descriptions.Item>
          {typeof turnCount === "number" && (
            <Descriptions.Item label="逐字稿发言">共 {turnCount} 条发言</Descriptions.Item>
          )}
          <Descriptions.Item label="输出篇幅">{detailLabel}</Descriptions.Item>
        </Descriptions>
      </div>
    </Modal>
  );
}
