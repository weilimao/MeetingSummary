import { CopyOutlined, DeleteOutlined, ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, Space, Tag } from "antd";
import type { QuickAnswerCardItem } from "../../hooks/useQuickAnswer";
import { copyRichMarkdown, copyText } from "../../utils/clipboard";
import { MarkdownView } from "../common/MarkdownView";

interface QuickAnswerCardProps {
  card: QuickAnswerCardItem;
  onRetry: (cardId: string) => void;
  onRemove: (cardId: string) => void;
  onNotifySuccess: (msg: string) => void;
  compact?: boolean;
}

export function QuickAnswerCard({
  card,
  onRetry,
  onRemove,
  onNotifySuccess,
  compact = false,
}: QuickAnswerCardProps) {
  const handleCopyPlain = async () => {
    if (await copyRichMarkdown(card.answer)) {
      onNotifySuccess("已复制回答文案");
    }
  };

  const handleCopyMd = async () => {
    if (await copyText(card.answer)) {
      onNotifySuccess("已复制 Markdown");
    }
  };

  return (
    <article className="quick-answer-card">
      <div className="quick-answer-card-head">
        <Space size={6} align="start" style={{ flex: 1, minWidth: 0 }}>
          <Tag color="blue" style={{ marginInlineEnd: 0, flexShrink: 0 }}>
            对方提问
          </Tag>
          <span className="qa-question-text">{card.question}</span>
          {card.usedMeetingContext && (
            <Tag color="cyan" style={{ marginInlineEnd: 0, flexShrink: 0 }}>
              结合会议
            </Tag>
          )}
          {card.roleLabel && (
            <Tag color="purple" style={{ marginInlineEnd: 0, flexShrink: 0 }}>
              {card.roleLabel}
            </Tag>
          )}
        </Space>
        <Space size={4} style={{ flexShrink: 0 }}>
          {card.loading && (
            <Tag color="processing" style={{ marginInlineEnd: 0 }}>
              生成中
            </Tag>
          )}
          <Button
            size="small"
            icon={<CopyOutlined />}
            disabled={!card.answer.trim()}
            title="复制回答文案"
            onClick={handleCopyPlain}
          >
            复制文案
          </Button>
          {!compact && (
            <Button
              size="small"
              type="text"
              icon={<CopyOutlined />}
              disabled={!card.answer.trim()}
              title="复制 Markdown"
              onClick={handleCopyMd}
            >
              MD
            </Button>
          )}
          <Button
            size="small"
            type="text"
            icon={<ReloadOutlined />}
            loading={card.loading}
            title="重新生成回答"
            aria-label={compact ? "重答" : undefined}
            onClick={() => onRetry(card.id)}
          >
            {compact ? null : "重答"}
          </Button>
          <Button
            size="small"
            type="text"
            icon={<DeleteOutlined />}
            aria-label="删除回答卡片"
            title="删除该条回答"
            onClick={() => onRemove(card.id)}
          />
        </Space>
      </div>
      {card.error && <Alert type="error" showIcon title={card.error} />}
      {card.answer && (
        <div className="quick-answer-card-body">
          <MarkdownView markdown={card.answer} viewMode="rendered" />
        </div>
      )}
    </article>
  );
}
