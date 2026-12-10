import {
  FullscreenOutlined,
  PoweroffOutlined,
  SendOutlined,
  SoundOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Alert, Button, Empty, Input, Segmented, Space, Switch, Tag, Tooltip } from "antd";
import { useState } from "react";
import type { QuickAnswerStyle } from "../../api/quickAnswerApi";
import type { QuickAnswerCardItem } from "../../hooks/useQuickAnswer";
import type { QuickAnswerTranscriptPayload } from "../../types/events";
import { computeRmsPercent } from "../../utils/format";
import { QuickAnswerCard } from "./QuickAnswerCard";

interface QuickAnswerFloatingViewProps {
  listening: boolean;
  switchingListen: boolean;
  remoteRms: number;
  threshold: number;
  error: string;
  onDismissError: () => void;
  autoAnswer: boolean;
  onToggleAutoAnswer: (val: boolean) => void;
  responseStyle: QuickAnswerStyle;
  onChangeResponseStyle: (style: QuickAnswerStyle) => void;
  transcripts: QuickAnswerTranscriptPayload[];
  qaCards: QuickAnswerCardItem[];
  captureExcluded: boolean;
  captureSupported: boolean;
  exiting: boolean;
  onToggleListening: () => void;
  onAskQuickAnswer: (question: string) => void;
  onRetryQuickAnswer: (cardId: string) => void;
  onRemoveCard: (cardId: string) => void;
  onExitFloating: () => void;
  onNotifySuccess: (msg: string) => void;
}

export function QuickAnswerFloatingView({
  listening,
  switchingListen,
  remoteRms,
  threshold,
  error,
  onDismissError,
  autoAnswer,
  onToggleAutoAnswer,
  responseStyle,
  onChangeResponseStyle,
  transcripts,
  qaCards,
  captureExcluded,
  captureSupported,
  exiting,
  onToggleListening,
  onAskQuickAnswer,
  onRetryQuickAnswer,
  onRemoveCard,
  onExitFloating,
  onNotifySuccess,
}: QuickAnswerFloatingViewProps) {
  const [draft, setDraft] = useState("");
  const meterPct = listening ? computeRmsPercent(remoteRms) : 0;
  const isVoiced = listening && remoteRms >= (threshold || 0.002);
  const recentTranscripts = transcripts.slice(0, 2);

  const captureTagTooltip = captureExcluded
    ? "已启用 Windows 防截屏保护，共享屏幕或录屏时他人看不到此浮窗"
    : captureSupported
      ? "未能启用 Windows 防截屏保护，共享屏幕时可能会被看到"
      : "当前系统低于 Windows 10 2004，无法对屏幕共享隐藏浮窗";

  const handleSend = () => {
    const trimmed = draft.trim();
    if (!trimmed) return;
    onAskQuickAnswer(trimmed);
    setDraft("");
  };

  return (
    <div className="qa-floating-shell" aria-label="AI 快速回答浮窗">
      <div className="qa-floating-header">
        <div className="qa-floating-header-top">
          <Space size={6} wrap>
            <Button
              size="small"
              type="primary"
              danger={listening}
              loading={switchingListen}
              icon={listening ? <PoweroffOutlined /> : <SoundOutlined />}
              onClick={onToggleListening}
            >
              {listening ? "停止远程监听" : "开启远程监听"}
            </Button>

            <div className="qa-floating-meter" title="仅采集系统远端扬声器声音，不采集本地麦克风">
              <div className="meter-track">
                <div
                  className={`meter-fill ${isVoiced ? "voiced" : ""}`}
                  style={{ width: `${meterPct}%` }}
                />
              </div>
            </div>
          </Space>

          <Space size={6} wrap>
            <Tooltip title={captureTagTooltip}>
              <Tag color={captureExcluded ? "success" : "warning"} style={{ marginInlineEnd: 0 }}>
                {captureExcluded ? "共享屏幕不可见" : "共享隐藏未生效"}
              </Tag>
            </Tooltip>
            <Button
              size="small"
              icon={<FullscreenOutlined />}
              loading={exiting}
              onClick={onExitFloating}
            >
              退出浮窗
            </Button>
          </Space>
        </div>

        <div className="qa-floating-row">
          <Space size={6}>
            <Switch
              size="small"
              checked={autoAnswer}
              onChange={onToggleAutoAnswer}
              aria-label="自动触发AI回答开关"
            />
            <span className="qa-floating-switch-label">自动回答</span>
          </Space>

          <Segmented
            size="small"
            value={responseStyle}
            onChange={(val) => onChangeResponseStyle(val as QuickAnswerStyle)}
            options={[
              { label: "精简", value: "concise" },
              { label: "详尽", value: "detailed" },
            ]}
          />
        </div>
      </div>

      {error && (
        <Alert type="error" showIcon closable title={error} onClose={onDismissError} />
      )}

      {recentTranscripts.length > 0 && (
        <div className="qa-floating-recent" aria-label="最近远程识别">
          {recentTranscripts.map((utt) => (
            <div key={utt.utterance_id} className="qa-floating-recent-item">
              <span className="qa-floating-recent-text" title={utt.text}>
                {utt.text}
              </span>
              <Button
                size="small"
                type="link"
                icon={<ThunderboltOutlined />}
                onClick={() => onAskQuickAnswer(utt.text)}
              >
                快速回答
              </Button>
            </div>
          ))}
        </div>
      )}

      <div className="qa-floating-cards">
        {qaCards.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={
              listening
                ? "正在监听远端声音，对方提问后将在此自动生成回答文案"
                : "开启远程监听或下方直接输入问题，即可在此获取可复述回答"
            }
          />
        ) : (
          <div className="quick-card-list">
            {qaCards.map((card) => (
              <QuickAnswerCard
                key={card.id}
                card={card}
                compact
                onRetry={onRetryQuickAnswer}
                onRemove={onRemoveCard}
                onNotifySuccess={onNotifySuccess}
              />
            ))}
          </div>
        )}
      </div>

      <div className="qa-floating-composer">
        <Input
          size="small"
          value={draft}
          placeholder="输入或粘贴对方问题，回车发送给 AI..."
          onChange={(e) => setDraft(e.target.value)}
          onPressEnter={handleSend}
        />
        <Button
          size="small"
          type="primary"
          icon={<SendOutlined />}
          disabled={!draft.trim()}
          onClick={handleSend}
        >
          发送
        </Button>
      </div>
    </div>
  );
}
