import { AudioOutlined, DeleteOutlined } from "@ant-design/icons";
import { Button, Card, Checkbox, Empty, Input, Select, Space, Tag, Typography } from "antd";
import { useEffect, useState } from "react";
import type { AppConfigPayload, RegisteredVoiceprint } from "../../types/config";

interface VoiceprintCardProps {
  config: AppConfigPayload | null;
  voiceprints: RegisteredVoiceprint[];
  onUpdateSpeakerSettings: (payload: {
    local_multi_speaker: boolean;
    enable_speaker_split: boolean;
    cluster_match_threshold: number;
  }) => Promise<void>;
  onEnrollVoiceprint: (name: string, role: string) => Promise<{
    voiceprint: RegisteredVoiceprint;
  }>;
  onDeleteVoiceprint: (speakerId: string) => Promise<void>;
}

export function VoiceprintCard(props: VoiceprintCardProps) {
  const {
    config,
    voiceprints,
    onUpdateSpeakerSettings,
    onEnrollVoiceprint,
    onDeleteVoiceprint,
  } = props;

  const [localMultiSpeaker, setLocalMultiSpeaker] = useState(true);
  const [speakerSplit, setSpeakerSplit] = useState(true);
  const [threshold, setThreshold] = useState("0.54");
  const [speakerFeedback, setSpeakerFeedback] = useState("");
  const [enrollName, setEnrollName] = useState("");
  const [enrollRole, setEnrollRole] = useState("");
  const [enrollFeedback, setEnrollFeedback] = useState("");
  const [enrolling, setEnrolling] = useState(false);

  useEffect(() => {
    if (!config) return;
    setLocalMultiSpeaker(config.speaker?.local_multi_speaker !== false);
    setSpeakerSplit(config.speaker?.enable_speaker_split !== false);
    const th = (config.speaker?.cluster_match_threshold ?? 0.54).toFixed(2);
    setThreshold(["0.48", "0.54", "0.60"].includes(th) ? th : "0.54");
  }, [config]);

  const applySpeakerChange = async (
    next: { localMulti: boolean; split: boolean; th: string },
    notice: string,
  ) => {
    setLocalMultiSpeaker(next.localMulti);
    setSpeakerSplit(next.split);
    setThreshold(next.th);
    try {
      await onUpdateSpeakerSettings({
        local_multi_speaker: next.localMulti,
        enable_speaker_split: next.split,
        cluster_match_threshold: parseFloat(next.th),
      });
      setSpeakerFeedback(notice);
    } catch (err) {
      setSpeakerFeedback(`切换失败：${(err as Error).message}`);
    }
  };

  const handleEnroll = async () => {
    const trimmedName = enrollName.trim();
    if (!trimmedName) {
      setEnrollFeedback("请先输入姓名再录制声纹。");
      return;
    }
    setEnrolling(true);
    setEnrollFeedback("请对着麦克风正常说话 3 秒钟...");
    try {
      const res = await onEnrollVoiceprint(trimmedName, enrollRole.trim());
      setEnrollFeedback(`录入成功：${res.voiceprint.display_name} (${res.voiceprint.role})`);
      setEnrollName("");
    } catch (err) {
      setEnrollFeedback(`录入失败：${(err as Error).message}`);
    } finally {
      setEnrolling(false);
    }
  };

  return (
    <Card title="已注册团队声纹库与多人分离" style={{ gridColumn: "1 / -1" }}>
      <div className="settings-form-grid">
        <Space orientation="vertical" size={8}>
          <Checkbox
            checked={localMultiSpeaker}
            onChange={(e) =>
              applySpeakerChange(
                { localMulti: e.target.checked, split: speakerSplit, th: threshold },
                e.target.checked
                  ? "已开启共用电脑多人声纹区分。"
                  : "已切换为单人专属模式（本地麦克风统一标为「我」）。",
              )
            }
          >
            共用电脑多人声纹区分（本地麦克风也按声音区分发言人）
          </Checkbox>

          <Checkbox
            checked={speakerSplit}
            onChange={(e) =>
              applySpeakerChange(
                { localMulti: localMultiSpeaker, split: e.target.checked, th: threshold },
                "已更新快衔接/抢话自动切分设置。",
              )
            }
          >
            快衔接/抢话自动切分（防多人连续对话合并为一条）
          </Checkbox>

          {speakerFeedback && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {speakerFeedback}
            </Typography.Text>
          )}
        </Space>

        <div className="field-block">
          <span className="field-label">多人区分灵敏度</span>
          <Select
            value={threshold}
            onChange={(val) =>
              applySpeakerChange(
                { localMulti: localMultiSpeaker, split: speakerSplit, th: val },
                `已更新多人声纹区分灵敏度为 ${val}。`,
              )
            }
            options={[
              { label: "宽松 (0.48，情绪波动大防分裂)", value: "0.48" },
              { label: "标准 (0.54，ERes2NetV2 推荐)", value: "0.54" },
              { label: "严格 (0.60，防同性别多人混淆)", value: "0.60" },
            ]}
          />
          <span className="field-hint">遇到多人被识别成同一人时可调至「严格」</span>
        </div>

        <div className="field-block">
          <span className="field-label">声纹录入 · 姓名</span>
          <Input
            value={enrollName}
            onChange={(e) => setEnrollName(e.target.value)}
            placeholder="姓名（如：张三）"
          />
          <span className="field-hint">开会前录一段 3 秒本人纯净声音，识别更稳</span>
        </div>

        <div className="field-block">
          <span className="field-label">角色 / 职位</span>
          <Space.Compact style={{ width: "100%" }}>
            <Input
              value={enrollRole}
              onChange={(e) => setEnrollRole(e.target.value)}
              placeholder="角色（如：技术负责人）"
            />
            <Button
              type="primary"
              ghost
              icon={<AudioOutlined />}
              loading={enrolling}
              onClick={handleEnroll}
            >
              录制 3 秒声纹入库
            </Button>
          </Space.Compact>
          {enrollFeedback && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {enrollFeedback}
            </Typography.Text>
          )}
        </div>
      </div>

      <div style={{ marginTop: 16 }}>
        {voiceprints.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无已注册声纹" />
        ) : (
          <Space wrap size={8}>
            {voiceprints.map((vp) => (
              <Tag
                key={vp.speaker_id}
                style={{ padding: "4px 10px", fontSize: 13 }}
                closeIcon={<DeleteOutlined />}
                onClose={(e) => {
                  e.preventDefault();
                  onDeleteVoiceprint(vp.speaker_id);
                }}
              >
                {vp.display_name}
                {vp.role ? ` (${vp.role})` : ""}
              </Tag>
            ))}
          </Space>
        )}
      </div>
    </Card>
  );
}
