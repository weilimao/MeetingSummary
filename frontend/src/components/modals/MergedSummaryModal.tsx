import { CopyOutlined, DownloadOutlined } from "@ant-design/icons";
import { Alert, Button, Modal, Segmented, Space, Tag } from "antd";
import { useState } from "react";
import type { MergedSummaryPreviewResponse, SummaryViewMode } from "../../types/meeting";
import { copyRichMarkdown, copyText, downloadMarkdownBlob } from "../../utils/clipboard";
import { MarkdownView } from "../common/MarkdownView";

interface MergedSummaryModalProps {
  open: boolean;
  mergedContext: MergedSummaryPreviewResponse | null;
  onClose: () => void;
  onNotifySuccess: (msg: string) => void;
}

export function MergedSummaryModal({
  open,
  mergedContext,
  onClose,
  onNotifySuccess,
}: MergedSummaryModalProps) {
  const [viewMode, setViewMode] = useState<SummaryViewMode>("rendered");
  const markdown = mergedContext?.merged_markdown || "";

  const handleCopyMd = async () => {
    if (await copyText(markdown)) onNotifySuccess("已复制合并纪要 Markdown");
  };

  const handleCopyRich = async () => {
    if (await copyRichMarkdown(markdown)) onNotifySuccess("已复制合并纪要正文");
  };

  const handleDownload = () => {
    if (!markdown.trim()) return;
    downloadMarkdownBlob("合并会议纪要.md", markdown);
    onNotifySuccess("已导出合并会议纪要 .md");
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width="min(920px, calc(100vw - 24px))"
      title={`已合并 ${mergedContext?.sources.length || 0} 场会议纪要`}
    >
      {mergedContext && (
        <>
          <Space wrap size={6} style={{ marginBottom: 10 }}>
            {mergedContext.sources.map((src) => (
              <Tag key={src.meeting_id} color="blue">
                {src.title}（{src.summary_label}）
              </Tag>
            ))}
          </Space>

          {mergedContext.skipped.length > 0 && (
            <Alert
              type="warning"
              showIcon
              style={{ marginBottom: 10 }}
              title={`以下 ${mergedContext.skipped.length} 场会议因未生成纪要已跳过：${mergedContext.skipped
                .map((s) => `${s.title}(${s.reason})`)
                .join("、")}`}
            />
          )}

          {mergedContext.truncated && (
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 10 }}
              title="合并总字数超过上下文预算，部分过长纪要已自动裁剪后半段"
            />
          )}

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
              <Button size="small" icon={<CopyOutlined />} onClick={handleCopyMd}>
                复制 MD
              </Button>
              <Button size="small" icon={<CopyOutlined />} onClick={handleCopyRich}>
                复制正文
              </Button>
              <Button size="small" type="primary" icon={<DownloadOutlined />} onClick={handleDownload}>
                导出合并 .md
              </Button>
            </Space>
          </div>

          <div className="archive-preview-body">
            <MarkdownView markdown={markdown} viewMode={viewMode} />
          </div>
        </>
      )}
    </Modal>
  );
}
