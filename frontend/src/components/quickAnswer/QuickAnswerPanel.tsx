import {
  ClearOutlined,
  EditOutlined,
  PoweroffOutlined,
  SendOutlined,
  SoundOutlined,
  SwitcherOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Alert, Button, Empty, Input, Segmented, Select, Space, Switch, Tag, Tooltip } from "antd";
import { useState } from "react";
import type { QuickAnswerStyle } from "../../api/quickAnswerApi";
import type { QuickAnswerCardItem } from "../../hooks/useQuickAnswer";
import type { QuickAnswerRoleConfig } from "../../types/config";
import type { QuickAnswerTranscriptPayload } from "../../types/events";
import type { SingleQaSourceKind } from "../../types/meeting";
import { computeRmsPercent, formatDateTime, formatMs } from "../../utils/format";
import { QuickAnswerRoleModal } from "../modals/QuickAnswerRoleModal";
import { QuickAnswerCard } from "./QuickAnswerCard";

interface QuickAnswerPanelProps {
  listening: boolean;
  switchingListen: boolean;
  mode: string | null;
  remoteRms: number;
  threshold: number;
  error: string;
  onDismissError: () => void;
  autoAnswer: boolean;
  onToggleAutoAnswer: (val: boolean) => void;
  hasMeeting: boolean;
  meetingTitle: string;
  hasFinalSummary: boolean;
  hasIncrementalSummary: boolean;
  includeMeetingContext: boolean;
  onToggleIncludeContext: (val: boolean) => void;
  contextSourceKind: SingleQaSourceKind;
  onChangeContextSourceKind: (kind: SingleQaSourceKind) => void;
  responseStyle: QuickAnswerStyle;
  onChangeResponseStyle: (style: QuickAnswerStyle) => void;
  roleName: string;
  rolePrompt: string;
  onSaveRole: (payload: QuickAnswerRoleConfig) => Promise<void>;
  transcripts: QuickAnswerTranscriptPayload[];
  qaCards: QuickAnswerCardItem[];
  onToggleListening: () => void;
  onAskQuickAnswer: (question: string) => void;
  onRetryQuickAnswer: (cardId: string) => void;
  onRemoveCard: (cardId: string) => void;
  onClearAll: () => void;
  onNotifySuccess: (msg: string) => void;
  floatingAvailable?: boolean;
  floatingSwitching?: boolean;
  onEnterFloating?: () => void;
}

export function QuickAnswerPanel({
  listening,
  switchingListen,
  mode,
  remoteRms,
  threshold,
  error,
  onDismissError,
  autoAnswer,
  onToggleAutoAnswer,
  hasMeeting,
  meetingTitle,
  hasFinalSummary,
  hasIncrementalSummary,
  includeMeetingContext,
  onToggleIncludeContext,
  contextSourceKind,
  onChangeContextSourceKind,
  responseStyle,
  onChangeResponseStyle,
  roleName,
  rolePrompt,
  onSaveRole,
  transcripts,
  qaCards,
  onToggleListening,
  onAskQuickAnswer,
  onRetryQuickAnswer,
  onRemoveCard,
  onClearAll,
  onNotifySuccess,
  floatingAvailable = false,
  floatingSwitching = false,
  onEnterFloating,
}: QuickAnswerPanelProps) {
  const [draft, setDraft] = useState("");
  const [roleModalOpen, setRoleModalOpen] = useState(false);
  const [savingRole, setSavingRole] = useState(false);

  const hasCustomRole = Boolean(roleName.trim() || rolePrompt.trim());
  const roleBadgeText = roleName.trim()
    ? `角色：${roleName.trim()}`
    : rolePrompt.trim()
      ? "自定义角色"
      : "通用快速回答 · 设置角色";

  const handleSaveRoleModal = async (payload: QuickAnswerRoleConfig) => {
    setSavingRole(true);
    try {
      await onSaveRole(payload);
      setRoleModalOpen(false);
      onNotifySuccess(
        payload.role_name || payload.role_prompt ? "已保存快速回答角色定位" : "已恢复为通用快速回答",
      );
    } finally {
      setSavingRole(false);
    }
  };

  const meterPct = listening ? computeRmsPercent(remoteRms) : 0;
  const isVoiced = listening && remoteRms >= (threshold || 0.002);

  const sourceOptions = [
    { label: "依据：近期逐字稿", value: "turns" },
    ...(hasFinalSummary ? [{ label: "依据：完整纪要", value: "final" }] : []),
    ...(hasIncrementalSummary ? [{ label: "依据：增量纪要", value: "incremental" }] : []),
  ];

  const handleSendManual = () => {
    const trimmed = draft.trim();
    if (!trimmed) return;
    onAskQuickAnswer(trimmed);
    setDraft("");
  };

  return (
    <div className="quick-answer-shell" aria-label="AI 快速回答工作区">
      <div className="quick-answer-toolbar">
        <Space wrap size={10}>
          <Button
            type="primary"
            danger={listening}
            loading={switchingListen}
            icon={listening ? <PoweroffOutlined /> : <SoundOutlined />}
            onClick={onToggleListening}
          >
            {listening ? "停止远程监听" : "开启远程监听"}
          </Button>

          <Tag color={listening ? "processing" : "default"} style={{ marginInlineEnd: 0 }}>
            {listening
              ? mode === "pipeline_tap"
                ? "监听远程中 · 共享流"
                : "监听远程中 · 独立流"
              : "未监听"}
          </Tag>

          <div className="quick-answer-meter" title="仅采集系统远端扬声器声音，不采集本地麦克风">
            <div className="meter-track">
              <div
                className={`meter-fill ${isVoiced ? "voiced" : ""}`}
                style={{ width: `${meterPct}%` }}
              />
            </div>
            <span className="meter-cell-state">{listening ? "远端收音" : "待机"}</span>
          </div>

          <Tooltip
            title={
              floatingAvailable
                ? "切换为置顶浮窗：共享屏幕时对方看不到，远程提问继续自动识别回答"
                : "仅桌面客户端支持：浮窗置顶，且共享屏幕时对他人不可见"
            }
          >
            <Button
              size="small"
              icon={<SwitcherOutlined />}
              disabled={!floatingAvailable || !onEnterFloating}
              loading={floatingSwitching}
              onClick={onEnterFloating}
              aria-label="切换为快捷浮窗模式"
            >
              浮窗模式
            </Button>
          </Tooltip>
        </Space>

        <Space wrap size={10}>
          <Tooltip title="开启后，每次检测到远程说话停顿并转写完成即自动发送给 AI 生成回答文案">
            <Space size={6}>
              <Switch
                size="small"
                checked={autoAnswer}
                onChange={onToggleAutoAnswer}
                aria-label="自动触发AI回答开关"
              />
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>自动回答</span>
            </Space>
          </Tooltip>

          <Tooltip
            title={
              hasMeeting
                ? `开启后将结合当前会议「${meetingTitle}」内容作答`
                : "当前工作台未打开会议记录，默认以通用助手模式快速回答"
            }
          >
            <Space size={6}>
              <Switch
                size="small"
                checked={hasMeeting && includeMeetingContext}
                disabled={!hasMeeting}
                onChange={onToggleIncludeContext}
                aria-label="结合当前会议内容开关"
              />
              <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>结合当前会议</span>
            </Space>
          </Tooltip>

          {hasMeeting && includeMeetingContext && (
            <Select
              size="small"
              style={{ minWidth: 145 }}
              value={contextSourceKind}
              options={sourceOptions}
              onChange={(val) => onChangeContextSourceKind(val as SingleQaSourceKind)}
              aria-label="快速回答上下文依据"
            />
          )}

          <Segmented
            size="small"
            value={responseStyle}
            onChange={(val) => onChangeResponseStyle(val as QuickAnswerStyle)}
            options={[
              { label: "精简话术", value: "concise" },
              { label: "详尽要点", value: "detailed" },
            ]}
          />

          <Button
            size="small"
            icon={<ClearOutlined />}
            disabled={transcripts.length === 0 && qaCards.length === 0}
            onClick={onClearAll}
          >
            清空
          </Button>
        </Space>
      </div>

      {error && (
        <Alert
          type="error"
          showIcon
          closable
          title={error}
          onClose={onDismissError}
        />
      )}

      <div className="quick-answer-grid">
        <section className="pane-card" aria-label="远程语音实时转写">
          <div className="pane-header">
            <span className="pane-title">远程声音实时转写</span>
            <Tag style={{ marginInlineEnd: 0 }}>共 {transcripts.length} 条</Tag>
          </div>
          <div className="pane-scroll">
            {transcripts.length === 0 ? (
              <Empty
                description={
                  listening
                    ? "正在收听远程扬声器声音，检测到完整说话停顿后会自动识别显示在这里..."
                    : "点击左上角「开启远程监听」，将专门收听远端声音并自动转写发送给 AI。"
                }
              />
            ) : (
              <div className="quick-utt-list">
                {transcripts.map((utt) => (
                  <div key={utt.utterance_id} className="quick-utt-item">
                    <div className="quick-utt-head">
                      <span>
                        {formatMs(utt.start_ms)} · {formatDateTime(utt.created_at)}
                      </span>
                      <Space size={4}>
                        <Button
                          size="small"
                          type="text"
                          icon={<EditOutlined />}
                          onClick={() => setDraft(utt.text)}
                        >
                          填入
                        </Button>
                        <Button
                          size="small"
                          type="link"
                          icon={<ThunderboltOutlined />}
                          onClick={() => onAskQuickAnswer(utt.text)}
                        >
                          快速回答
                        </Button>
                      </Space>
                    </div>
                    <div className="quick-utt-text">{utt.text}</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </section>

        <section className="pane-card" aria-label="AI 快速回答文案">
          <div className="pane-header">
            <span className="pane-title">AI 快速回答文案</span>
            <Space size={6} wrap>
              {hasMeeting && includeMeetingContext && (
                <Tag color="geekblue" style={{ marginInlineEnd: 0 }}>
                  已关联：{meetingTitle}
                </Tag>
              )}
              <Tooltip
                title={
                  rolePrompt.trim() ||
                  "点击自定义 AI 的角色定位、个人背景与回答要求"
                }
              >
                <Button
                  size="small"
                  type={hasCustomRole ? "primary" : "default"}
                  ghost={hasCustomRole}
                  icon={<EditOutlined />}
                  onClick={() => setRoleModalOpen(true)}
                  aria-label="设置 AI 快速回答角色定位"
                >
                  {roleBadgeText}
                </Button>
              </Tooltip>
            </Space>
          </div>

          <div className="pane-scroll">
            {qaCards.length === 0 ? (
              <Empty description="收到远程提问或手动发送问题后，AI 将在此流式生成可直接开口复述的回答文案。" />
            ) : (
              <div className="quick-card-list">
                {qaCards.map((card) => (
                  <QuickAnswerCard
                    key={card.id}
                    card={card}
                    onRetry={onRetryQuickAnswer}
                    onRemove={onRemoveCard}
                    onNotifySuccess={onNotifySuccess}
                  />
                ))}
              </div>
            )}
          </div>

          <div className="qa-composer">
            <div className="qa-input-bar">
              <Input
                value={draft}
                placeholder="也可以直接输入或编辑对方的问题，发送给 AI 生成回答文案..."
                onChange={(e) => setDraft(e.target.value)}
                onPressEnter={handleSendManual}
              />
              <Button
                type="primary"
                icon={<SendOutlined />}
                disabled={!draft.trim()}
                onClick={handleSendManual}
              >
                发送给 AI
              </Button>
            </div>
          </div>
        </section>
      </div>

      <QuickAnswerRoleModal
        open={roleModalOpen}
        initialRoleName={roleName}
        initialRolePrompt={rolePrompt}
        saving={savingRole}
        onCancel={() => setRoleModalOpen(false)}
        onSave={handleSaveRoleModal}
      />
    </div>
  );
}
