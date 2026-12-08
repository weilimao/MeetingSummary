import { CopyOutlined, DownloadOutlined } from "@ant-design/icons";
import { Button, Empty, Modal, Segmented, Space, Spin } from "antd";
import { useEffect, useState } from "react";
import type { SummaryViewMode } from "../../types/meeting";
import {
  copyRichMarkdown,
  copyText,
  downloadMeetingArchive,
  fetchMeetingArchiveMarkdown,
} from "../../utils/clipboard";
import { MarkdownView } from "../common/MarkdownView";

interface ArchivePreviewModalProps {
  open: boolean;
  meetingId: string | null;
  meetingTitle: string;
  onClose: () => void;
  onNotifySuccess: (msg: string) => void;
  onNotifyError: (msg: string) => void;
}

export function ArchivePreviewModal({
  open,
  meetingId,
  meetingTitle,
  onClose,
  onNotifySuccess,
  onNotifyError,
}: ArchivePreviewModalProps) {
  const [loading, setLoading] = useState(false);
  const [markdown, setMarkdown] = useState("");
  const [errorText, setErrorText] = useState("");
  const [viewMode, setViewMode] = useState<SummaryViewMode>("rendered");

  useEffect(() => {
    if (!open || !meetingId) return;
    let cancelled = false;
    setLoading(true);
    setErrorText("");
    fetchMeetingArchiveMarkdown(meetingId)
      .then((text) => {
        if (!cancelled) setMarkdown(text);
      })
      .catch((err) => {
        if (!cancelled) {
          setMarkdown("");
          setErrorText((err as Error).message);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, meetingId]);

  const handleCopyMd = async () => {
    if (await copyText(markdown)) onNotifySuccess("已复制全文 Markdown");
  };

  const handleCopyRich = async () => {
    if (await copyRichMarkdown(markdown)) onNotifySuccess("已复制富文本正文");
  };

  const handleDownload = async () => {
    if (!meetingId) return;
    try {
      await downloadMeetingArchive(meetingId, meetingTitle);
      onNotifySuccess("已导出完整会议归档");
    } catch (err) {
      onNotifyError(`导出失败：${(err as Error).message}`);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width="min(900px, calc(100vw - 24px))"
      title={`${meetingTitle || "会议记录"} — 完整 Markdown 预览`}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 8,
          marginBottom: 12,
        }}
      >
        <Segmented
          size="small"
          value={viewMode}
          onChange={(val) => setViewMode(val as SummaryViewMode)}
          options={[
            { label: "渲染视图", value: "rendered" },
            { label: "Markdown 源码", value: "raw" },
          ]}
        />
        <Space wrap size={6}>
          <Button size="small" icon={<CopyOutlined />} disabled={!markdown} onClick={handleCopyMd}>
            复制全文 MD
          </Button>
          <Button size="small" icon={<CopyOutlined />} disabled={!markdown} onClick={handleCopyRich}>
            复制正文
          </Button>
          <Button
            size="small"
            type="primary"
            icon={<DownloadOutlined />}
            disabled={!meetingId}
            onClick={handleDownload}
          >
            下载 .md
          </Button>
        </Space>
      </div>

      <div
        style={{
          minHeight: 240,
          maxHeight: "65vh",
          overflowY: "auto",
          padding: 16,
          borderRadius: 10,
          border: "1px solid var(--border-color)",
          background: "var(--bg-subtle)",
        }}
      >
        {loading ? (
          <div style={{ display: "flex", justifyContent: "center", padding: 48 }}>
            <Spin description="正在加载完整会议文档..." />
          </div>
        ) : errorText ? (
          <Empty description={`加载失败：${errorText}`} />
        ) : !markdown.trim() ? (
          <Empty description="暂无可预览内容" />
        ) : (
          <MarkdownView markdown={markdown} viewMode={viewMode} />
        )}
      </div>
    </Modal>
  );
}
