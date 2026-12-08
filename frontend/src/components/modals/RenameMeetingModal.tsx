import { Input, Modal } from "antd";
import { useEffect, useState } from "react";

interface RenameMeetingModalProps {
  open: boolean;
  initialTitle: string;
  confirmLoading?: boolean;
  onCancel: () => void;
  onConfirm: (nextTitle: string) => Promise<void>;
}

export function RenameMeetingModal({
  open,
  initialTitle,
  confirmLoading = false,
  onCancel,
  onConfirm,
}: RenameMeetingModalProps) {
  const [draftTitle, setDraftTitle] = useState(initialTitle);

  useEffect(() => {
    if (open) {
      setDraftTitle(initialTitle || "");
    }
  }, [open, initialTitle]);

  const handleOk = async () => {
    const trimmed = draftTitle.trim();
    if (!trimmed) return;
    await onConfirm(trimmed);
  };

  return (
    <Modal
      open={open}
      title="编辑会议名称"
      okText="保存"
      cancelText="取消"
      confirmLoading={confirmLoading}
      okButtonProps={{ disabled: !draftTitle.trim() }}
      onCancel={onCancel}
      onOk={handleOk}
    >
      <div className="field-block" style={{ marginTop: 8 }}>
        <span className="field-label">会议主题</span>
        <Input
          value={draftTitle}
          maxLength={120}
          autoFocus
          placeholder="请输入新的会议名称"
          onChange={(e) => setDraftTitle(e.target.value)}
          onPressEnter={handleOk}
        />
      </div>
    </Modal>
  );
}
