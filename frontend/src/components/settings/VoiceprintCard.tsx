import { AudioOutlined, DeleteOutlined, ReloadOutlined, UploadOutlined } from "@ant-design/icons";
import { Alert, Button, Card, Checkbox, Input, Select, Space, Tag } from "antd";
import { useEffect, useRef, useState } from "react";
import type { AppConfigPayload, RegisteredVoiceprint, VoiceprintEnrollResult } from "../../types/config";

const ENROLL_DURATION_SECONDS = 4;

export const VOICEPRINT_READING_SCRIPTS = [
  "大家好，我是今天的参会人，接下来我将同步本阶段的项目进度与重点问题。",
  "请帮我记录一下会议纪要，今天的讨论重点包括方案确认、排期评估与风险跟进。",
  "现在正在进行声纹录入测试，请在安静环境下保持正常语速和音量朗读这段话。",
  "Hello everyone，今天我们来对齐一下接口联调、版本发布与线上稳定性指标。",
];

const REGISTRY_PRESETS = [
  { label: "宽松 (0.50，跨句/变声调更易命中)", value: "0.50" },
  { label: "标准 (0.55，ERes2NetV2 推荐)", value: "0.55" },
  { label: "严格 (0.62，防同性别多人误认)", value: "0.62" },
];

interface VoiceprintCardProps {
  config: AppConfigPayload | null;
  voiceprints: RegisteredVoiceprint[];
  onUpdateSpeakerSettings: (payload: {
    local_multi_speaker: boolean;
    enable_speaker_split: boolean;
    cluster_match_threshold: number;
    registry_match_threshold?: number;
  }) => Promise<void>;
  onEnrollVoiceprint: (
    name: string,
    role: string,
    durationSeconds?: number,
  ) => Promise<VoiceprintEnrollResult>;
  onImportVoiceprint?: (
    name: string,
    role: string,
    file: File,
  ) => Promise<VoiceprintEnrollResult>;
  onDeleteVoiceprint: (speakerId: string) => Promise<void>;
}

export function VoiceprintCard(props: VoiceprintCardProps) {
  const {
    config,
    voiceprints,
    onUpdateSpeakerSettings,
    onEnrollVoiceprint,
    onImportVoiceprint,
    onDeleteVoiceprint,
  } = props;

  const [localMultiSpeaker, setLocalMultiSpeaker] = useState(true);
  const [speakerSplit, setSpeakerSplit] = useState(true);
  const [threshold, setThreshold] = useState("0.54");
  const [registryThreshold, setRegistryThreshold] = useState("0.55");
  const [speakerFeedback, setSpeakerFeedback] = useState("");
  const [enrollName, setEnrollName] = useState("");
  const [enrollRole, setEnrollRole] = useState("");
  const [enrollFeedback, setEnrollFeedback] = useState("");
  const [enrolling, setEnrolling] = useState(false);
  const [importing, setImporting] = useState(false);
  const [countdownSec, setCountdownSec] = useState(0);
  const [scriptIndex, setScriptIndex] = useState(0);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!config) return;
    setLocalMultiSpeaker(config.speaker?.local_multi_speaker !== false);
    setSpeakerSplit(config.speaker?.enable_speaker_split !== false);
    const th = (config.speaker?.cluster_match_threshold ?? 0.54).toFixed(2);
    setThreshold(["0.48", "0.54", "0.60"].includes(th) ? th : "0.54");
    const regTh = (config.speaker?.registry_match_threshold ?? 0.55).toFixed(2);
    setRegistryThreshold(regTh);
  }, [config]);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, []);

  const stopCountdown = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setCountdownSec(0);
  };

  const applySpeakerChange = async (
    next: { localMulti: boolean; split: boolean; th: string; regTh: string },
    notice: string,
  ) => {
    setLocalMultiSpeaker(next.localMulti);
    setSpeakerSplit(next.split);
    setThreshold(next.th);
    setRegistryThreshold(next.regTh);
    try {
      await onUpdateSpeakerSettings({
        local_multi_speaker: next.localMulti,
        enable_speaker_split: next.split,
        cluster_match_threshold: parseFloat(next.th),
        registry_match_threshold: parseFloat(next.regTh),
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
    setCountdownSec(ENROLL_DURATION_SECONDS);
    setEnrollFeedback(`请对着麦克风匀速朗读上方文字（约 ${ENROLL_DURATION_SECONDS} 秒）...`);
    timerRef.current = window.setInterval(() => {
      setCountdownSec((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    try {
      const res = await onEnrollVoiceprint(trimmedName, enrollRole.trim(), ENROLL_DURATION_SECONDS);
      const secText = res.voiced_ms ? `，有效人声 ${(res.voiced_ms / 1000).toFixed(1)} 秒` : "";
      const sampleText = res.voiceprint.sample_count > 1 ? `，已融合第 ${res.voiceprint.sample_count} 次样本` : "";
      setEnrollFeedback(
        `录入成功：${res.voiceprint.display_name} (${res.voiceprint.role})${secText}${sampleText}`,
      );
      setEnrollName("");
    } catch (err) {
      setEnrollFeedback(`录入失败：${(err as Error).message}`);
    } finally {
      stopCountdown();
      setEnrolling(false);
    }
  };

  const handleTriggerImport = () => {
    if (!enrollName.trim()) {
      setEnrollFeedback("请先输入姓名再导入音频识别声纹。");
      return;
    }
    fileInputRef.current?.click();
  };

  const handleImportFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !onImportVoiceprint) return;
    const trimmedName = enrollName.trim();
    if (!trimmedName) {
      setEnrollFeedback("请先输入姓名再导入音频识别声纹。");
      return;
    }

    setImporting(true);
    setEnrollFeedback(`正在从「${file.name}」提取声纹特征...`);
    try {
      const res = await onImportVoiceprint(trimmedName, enrollRole.trim(), file);
      const secText = res.voiced_ms ? `，有效人声 ${(res.voiced_ms / 1000).toFixed(1)} 秒` : "";
      const sampleText = res.voiceprint.sample_count > 1 ? `，已融合第 ${res.voiceprint.sample_count} 次样本` : "";
      setEnrollFeedback(
        `导入成功：${res.voiceprint.display_name} (${res.voiceprint.role})${secText}${sampleText}`,
      );
      setEnrollName("");
    } catch (err) {
      setEnrollFeedback(`导入失败：${(err as Error).message}`);
    } finally {
      setImporting(false);
    }
  };

  const regOptions = REGISTRY_PRESETS.some((item) => item.value === registryThreshold)
    ? REGISTRY_PRESETS
    : [
        ...REGISTRY_PRESETS,
        { label: `当前配置 (${registryThreshold}，偏高易漏识)`, value: registryThreshold },
      ];
  const isLegacyHighThreshold = parseFloat(registryThreshold) >= 0.68;
  const currentScript = VOICEPRINT_READING_SCRIPTS[scriptIndex % VOICEPRINT_READING_SCRIPTS.length];

  return (
    <Card title="已注册团队声纹库与多人分离">
      <div className="settings-section">
        <div className="settings-section-title">多人分离设置</div>
        <Space orientation="vertical" size={8}>
          <Checkbox
            checked={localMultiSpeaker}
            onChange={(e) =>
              applySpeakerChange(
                {
                  localMulti: e.target.checked,
                  split: speakerSplit,
                  th: threshold,
                  regTh: registryThreshold,
                },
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
                {
                  localMulti: localMultiSpeaker,
                  split: e.target.checked,
                  th: threshold,
                  regTh: registryThreshold,
                },
                "已更新快衔接/抢话自动切分设置。",
              )
            }
          >
            快衔接/抢话自动切分（防多人连续对话合并为一条）
          </Checkbox>
        </Space>

        <div className="settings-form-grid" style={{ marginTop: 12 }}>
          <div className="field-block">
            <span className="field-label">声纹库匹配灵敏度</span>
            <Select
              value={registryThreshold}
              onChange={(val) =>
                applySpeakerChange(
                  {
                    localMulti: localMultiSpeaker,
                    split: speakerSplit,
                    th: threshold,
                    regTh: val,
                  },
                  `已更新已注册声纹匹配阈值为 ${val}。`,
                )
              }
              options={regOptions}
            />
            <span className="field-hint">控制录过的声纹多容易命中本人姓名</span>
          </div>

          <div className="field-block">
            <span className="field-label">多人区分灵敏度</span>
            <Select
              value={threshold}
              onChange={(val) =>
                applySpeakerChange(
                  {
                    localMulti: localMultiSpeaker,
                    split: speakerSplit,
                    th: val,
                    regTh: registryThreshold,
                  },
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
        </div>

        {isLegacyHighThreshold && (
          <Alert
            type="warning"
            showIcon
            style={{ marginTop: 10 }}
            title={`当前声纹库匹配阈值为 ${registryThreshold}（旧版偏高默认值），可能导致已录声纹仍显示为「本地发言人」。`}
            action={
              <Button
                size="small"
                type="primary"
                onClick={() =>
                  applySpeakerChange(
                    {
                      localMulti: localMultiSpeaker,
                      split: speakerSplit,
                      th: threshold,
                      regTh: "0.55",
                    },
                    "已将声纹库匹配阈值调整为推荐值 0.55。",
                  )
                }
              >
                切至推荐 0.55
              </Button>
            }
          />
        )}

        {speakerFeedback && <div className="settings-feedback">{speakerFeedback}</div>}
      </div>

      <div className="settings-section">
        <div className="settings-section-title">录入新声纹</div>
        <div className="settings-form-grid">
          <div className="field-block">
            <span className="field-label">姓名</span>
            <Input
              value={enrollName}
              onChange={(e) => setEnrollName(e.target.value)}
              placeholder="姓名（如：张三）"
            />
          </div>

          <div className="field-block">
            <span className="field-label">角色 / 职位</span>
            <Input
              value={enrollRole}
              onChange={(e) => setEnrollRole(e.target.value)}
              placeholder="角色（如：技术负责人）"
            />
          </div>
        </div>

        <div className="voiceprint-script-box">
          <div className="voiceprint-script-head">
            <span className="voiceprint-script-title">朗读参考文本（请按开会正常语速清晰朗读）</span>
            <Button
              type="link"
              size="small"
              icon={<ReloadOutlined />}
              onClick={() => setScriptIndex((prev) => (prev + 1) % VOICEPRINT_READING_SCRIPTS.length)}
              style={{ padding: 0, height: "auto" }}
            >
              换一句
            </Button>
          </div>
          <div className="voiceprint-script-text">{currentScript}</div>
        </div>

        <div className="voiceprint-actions-row">
          <Button
            type="primary"
            ghost
            icon={<AudioOutlined />}
            loading={enrolling}
            disabled={importing}
            onClick={handleEnroll}
          >
            {enrolling && countdownSec > 0
              ? `正在录音，请朗读 (${countdownSec}s)...`
              : `录制 ${ENROLL_DURATION_SECONDS} 秒声纹入库`}
          </Button>

          {onImportVoiceprint && (
            <>
              <input
                ref={fileInputRef}
                type="file"
                accept="audio/*,.wav,.mp3,.flac,.ogg,.m4a,.aac,.webm,.mp4,.opus"
                style={{ display: "none" }}
                onChange={handleImportFileChange}
              />
              <Button
                icon={<UploadOutlined />}
                loading={importing}
                disabled={enrolling}
                onClick={handleTriggerImport}
              >
                导入音频识别声纹
              </Button>
            </>
          )}
        </div>
        <div className="field-hint" style={{ marginTop: 6 }}>
          支持麦克风朗读入库，或导入单人纯净语音文件（WAV / MP3 / M4A / FLAC / OGG），同姓名重复录入可融合多条样本提升准确率
        </div>
        {enrollFeedback && <div className="settings-feedback">{enrollFeedback}</div>}
      </div>

      <div className="settings-section">
        <div className="settings-section-title">
          已注册声纹
          <span className="settings-section-count">（{voiceprints.length}）</span>
        </div>
        {voiceprints.length === 0 ? (
          <div className="voiceprint-empty">暂无已注册声纹</div>
        ) : (
          <div className="voiceprint-tag-list">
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
                {vp.sample_count > 1 ? ` · ${vp.sample_count}样本` : ""}
              </Tag>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}
