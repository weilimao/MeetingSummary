import {
  CheckOutlined,
  CopyOutlined,
  FileSearchOutlined,
  FileTextOutlined,
  ProfileOutlined,
  RobotOutlined,
} from "@ant-design/icons";
import { Alert, Button, Input, Modal, Space, Tag, Typography } from "antd";
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import type { MeetingListItem } from "../../types/meeting";
import { copyText } from "../../utils/clipboard";
import { formatMeetingTimeRange } from "../../utils/format";
import {
  type MeetingMcpContentKind,
  buildMeetingMcpPrompt,
  getMeetingMcpOptions,
} from "../../utils/mcpPrompt";

interface ShareMeetingMcpModalProps {
  open: boolean;
  meeting: MeetingListItem | null;
  onCancel: () => void;
  onNotifySuccess?: (msg: string) => void;
  onNotifyError?: (msg: string) => void;
}

const OPTION_ICONS: Record<MeetingMcpContentKind, ReactNode> = {
  incremental: <FileSearchOutlined />,
  final: <ProfileOutlined />,
  transcript: <FileTextOutlined />,
};

export function ShareMeetingMcpModal({
  open,
  meeting,
  onCancel,
  onNotifySuccess,
  onNotifyError,
}: ShareMeetingMcpModalProps) {
  const [copiedKind, setCopiedKind] = useState<MeetingMcpContentKind | null>(null);
  const [fallbackPrompt, setFallbackPrompt] = useState<{ label: string; text: string } | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!open) {
      setCopiedKind(null);
      setFallbackPrompt(null);
    }
  }, [open, meeting?.meeting_id]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const options = useMemo(
    () => (meeting ? getMeetingMcpOptions(meeting) : []),
    [meeting],
  );
  const allUnavailable = options.length > 0 && options.every((opt) => !opt.available);
  const meetingTitle = (meeting?.title || "").trim() || "未命名会议";
  const timeRange = meeting ? formatMeetingTimeRange(meeting.started_at, meeting.ended_at) : "";

  const handleCopyOption = async (kind: MeetingMcpContentKind, label: string) => {
    if (!meeting) return;
    const promptText = buildMeetingMcpPrompt(meeting, kind);
    const ok = await copyText(promptText);
    if (ok) {
      setFallbackPrompt(null);
      setCopiedKind(kind);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => {
        setCopiedKind((prev) => (prev === kind ? null : prev));
      }, 2000);
      onNotifySuccess?.(`已复制「${label}」MCP 提示词，可直接发送给 AI`);
    } else {
      setFallbackPrompt({ label, text: promptText });
      onNotifyError?.(`自动复制「${label}」提示词失败，请手动全选下方内容复制`);
    }
  };

  return (
    <Modal
      open={open && Boolean(meeting)}
      destroyOnHidden
      title={
        <Space size={8}>
          <RobotOutlined style={{ color: "var(--brand-primary)" }} />
          <span>将本次会议通过 MCP 告诉 AI</span>
        </Space>
      }
      footer={
        <Button onClick={onCancel}>关闭</Button>
      }
      onCancel={onCancel}
    >
      <div className="mcp-share-modal-body">
        <Alert
          type={allUnavailable ? "warning" : "info"}
          showIcon
          title={
            allUnavailable
              ? "当前会议暂无可供读取的内容"
              : "点击下方可用内容，即可复制对应的 MCP 获取提示词"
          }
          description={
            allUnavailable
              ? "该会议尚未生成增量/完整纪要且暂无发言逐字稿，暂无法通过 MCP 获取内容。"
              : "复制后粘贴到已接入「ai-meeting-summary」MCP 服务的 AI 客户端，AI 即可自动拉取本场会议对应内容。"
          }
        />

        {meeting && (
          <div className="mcp-share-meeting-meta">
            <div className="mcp-share-meeting-title" title={meetingTitle}>
              {meetingTitle}
            </div>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              会议 ID：<code>{meeting.meeting_id}</code>
              {timeRange ? ` · ${timeRange}` : ""}
            </Typography.Text>
          </div>
        )}

        <div className="mcp-share-options" role="group" aria-label="选择要通过 MCP 告诉 AI 的会议内容">
          {options.map((opt) => {
            const isCopied = copiedKind === opt.kind;
            return (
              <button
                key={opt.kind}
                type="button"
                className={[
                  "mcp-share-option-btn",
                  !opt.available ? "is-disabled" : "",
                  isCopied ? "is-copied" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                disabled={!opt.available}
                onClick={() => handleCopyOption(opt.kind, opt.label)}
              >
                <div className="mcp-share-option-main">
                  <div className="mcp-share-option-head">
                    <span className="mcp-share-option-icon">{OPTION_ICONS[opt.kind]}</span>
                    <span className="mcp-share-option-title">{opt.label}</span>
                    <Tag
                      color={opt.available ? "blue" : "default"}
                      style={{ marginInlineEnd: 0 }}
                    >
                      {opt.availabilityBadge}
                    </Tag>
                  </div>
                  <div className="mcp-share-option-desc">{opt.description}</div>
                </div>
                <span className="mcp-share-option-action">
                  {isCopied ? (
                    <>
                      <CheckOutlined />
                      <span>已复制</span>
                    </>
                  ) : (
                    <>
                      <CopyOutlined />
                      <span>{opt.available ? "复制提示词" : "不可用"}</span>
                    </>
                  )}
                </span>
              </button>
            );
          })}
        </div>

        {fallbackPrompt && (
          <div className="mcp-share-fallback">
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              「{fallbackPrompt.label}」提示词内容（请手动 Ctrl+C 复制）：
            </Typography.Text>
            <Input.TextArea
              readOnly
              autoSize={{ minRows: 4, maxRows: 8 }}
              value={fallbackPrompt.text}
              onFocus={(e) => e.currentTarget.select()}
            />
          </div>
        )}
      </div>
    </Modal>
  );
}
