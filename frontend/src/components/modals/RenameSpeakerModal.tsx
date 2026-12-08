import { Checkbox, Input, Modal, Space } from "antd";
import { useEffect, useState } from "react";
import type { SpeakerProfile } from "../../types/meeting";

interface RenameSpeakerModalProps {
  speaker: SpeakerProfile | null;
  onCancel: () => void;
  onSave: (payload: {
    speaker_id: string;
    display_name: string;
    role: string;
    persist_voiceprint: boolean;
  }) => Promise<void>;
}

export function RenameSpeakerModal({ speaker, onCancel, onSave }: RenameSpeakerModalProps) {
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState("");
  const [persistVp, setPersistVp] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!speaker) return;
    setDisplayName(speaker.display_name || "");
    setRole(speaker.role || "");
    const isMe = speaker.speaker_id === "local_me";
    setPersistVp(!isMe);
  }, [speaker]);

  const handleOk = async () => {
    if (!speaker || !displayName.trim()) return;
    setSubmitting(true);
    try {
      await onSave({
        speaker_id: speaker.speaker_id,
        display_name: displayName.trim(),
        role: role.trim(),
        persist_voiceprint: persistVp,
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={Boolean(speaker)}
      title="标注发言人姓名与角色"
      okText="确认更新"
      cancelText="取消"
      confirmLoading={submitting}
      onCancel={onCancel}
      onOk={handleOk}
    >
      <Space orientation="vertical" size={12} style={{ width: "100%", marginTop: 8 }}>
        <div className="field-block">
          <span className="field-label">姓名 / 称呼</span>
          <Input
            value={displayName}
            placeholder="例如：张工"
            onChange={(e) => setDisplayName(e.target.value)}
          />
        </div>
        <div className="field-block">
          <span className="field-label">会议角色</span>
          <Input
            value={role}
            placeholder="例如：后端负责人 / 产品经理"
            onChange={(e) => setRole(e.target.value)}
          />
        </div>
        <Checkbox
          checked={persistVp}
          disabled={speaker?.speaker_id === "local_me"}
          onChange={(e) => setPersistVp(e.target.checked)}
        >
          保存到本地声纹库（下次开会听到该声音自动认出）
        </Checkbox>
      </Space>
    </Modal>
  );
}
