import { Button, Input, Modal, Space } from "antd";
import { useEffect, useState } from "react";
import type { QuickAnswerRoleConfig } from "../../types/config";

interface QuickAnswerRoleModalProps {
  open: boolean;
  initialRoleName: string;
  initialRolePrompt: string;
  saving?: boolean;
  onCancel: () => void;
  onSave: (payload: QuickAnswerRoleConfig) => Promise<void>;
}

export function QuickAnswerRoleModal({
  open,
  initialRoleName,
  initialRolePrompt,
  saving = false,
  onCancel,
  onSave,
}: QuickAnswerRoleModalProps) {
  const [roleName, setRoleName] = useState(initialRoleName);
  const [rolePrompt, setRolePrompt] = useState(initialRolePrompt);

  useEffect(() => {
    if (open) {
      setRoleName(initialRoleName || "");
      setRolePrompt(initialRolePrompt || "");
    }
  }, [open, initialRoleName, initialRolePrompt]);

  const handleSave = async () => {
    await onSave({
      role_name: roleName.trim(),
      role_prompt: rolePrompt.trim(),
    });
  };

  const handleResetDefault = async () => {
    setRoleName("");
    setRolePrompt("");
    await onSave({ role_name: "", role_prompt: "" });
  };

  return (
    <Modal
      open={open}
      title="自定义 AI 快速回答角色定位"
      onCancel={onCancel}
      footer={
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Button
            disabled={saving || (!roleName.trim() && !rolePrompt.trim())}
            onClick={handleResetDefault}
          >
            恢复通用模式
          </Button>
          <Space>
            <Button disabled={saving} onClick={onCancel}>
              取消
            </Button>
            <Button type="primary" loading={saving} onClick={handleSave}>
              保存设定
            </Button>
          </Space>
        </div>
      }
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 8 }}>
        <div className="field-block">
          <span className="field-label">角色定位 / 身份名称（选填）</span>
          <Input
            value={roleName}
            maxLength={64}
            autoFocus
            placeholder="例如：资深前端工程师（面试模式）、项目技术负责人、售前顾问"
            onChange={(e) => setRoleName(e.target.value)}
            onPressEnter={handleSave}
          />
        </div>

        <div className="field-block">
          <span className="field-label">角色背景与回答要求（选填）</span>
          <Input.TextArea
            value={rolePrompt}
            rows={4}
            maxLength={1000}
            showCount
            placeholder="例如：我有 5 年 React/TypeScript 经验，正在参加技术面试。请用第一人称实战口吻作答，先给明确结论，再结合项目经验与关键细节补充。"
            onChange={(e) => setRolePrompt(e.target.value)}
          />
        </div>
      </div>
    </Modal>
  );
}
