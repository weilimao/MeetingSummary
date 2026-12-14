import { ApiOutlined, ClockCircleOutlined, SaveOutlined, SyncOutlined } from "@ant-design/icons";
import { Button, Card, Input, InputNumber, Select } from "antd";
import { useEffect, useRef, useState } from "react";
import type { AppConfigPayload, LLMProviderName } from "../../types/config";
import type { DetailLevel } from "../../types/meeting";
import { VirtualSearchSelect } from "../common/VirtualSearchSelect";
import {
  DEFAULT_INCREMENTAL_INTERVAL_SECONDS,
  DEFAULT_INCREMENTAL_MIN_NEW_TURNS,
  IncrementalTriggerFields,
} from "./IncrementalTriggerFields";

interface LlmSettingsCardProps {
  config: AppConfigPayload | null;
  summaryDetailLevel: DetailLevel;
  onSaveLlm: (payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
    model: string;
    max_tokens: number;
    summary_detail_level: DetailLevel;
  }) => Promise<void>;
  onSaveIncrementalSettings?: (payload: {
    summary_interval_seconds: number;
    summary_min_new_turns: number;
  }) => Promise<unknown>;
  onTestLlm: () => Promise<{ ok: boolean; provider: string; model: string; reply: string }>;
  onFetchModels?: (payload: {
    profile_name: string;
    provider: LLMProviderName;
    base_url: string;
    api_key: string;
  }) => Promise<{ ok: boolean; provider: string; models: string[]; count: number }>;
  onRevealLlmKey: (profileName: string) => Promise<{ profile_name: string; api_key: string }>;
}

export function LlmSettingsCard({
  config,
  summaryDetailLevel,
  onSaveLlm,
  onSaveIncrementalSettings,
  onTestLlm,
  onFetchModels,
  onRevealLlmKey,
}: LlmSettingsCardProps) {
  const [profileName, setProfileName] = useState("openai_default");
  const profileNameRef = useRef("openai_default");
  const [provider, setProvider] = useState<LLMProviderName>("openai");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [modelsByProfile, setModelsByProfile] = useState<Record<string, string[]>>({});
  const [fetchingModels, setFetchingModels] = useState(false);
  const [apiKey, setApiKey] = useState("");
  const [apiKeyVisible, setApiKeyVisible] = useState(false);
  const [revealingKey, setRevealingKey] = useState(false);
  const [apiKeyPlaceholder, setApiKeyPlaceholder] = useState("sk-...");
  const [maxTokens, setMaxTokens] = useState(4096);
  const [feedback, setFeedback] = useState("");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);

  const syncProfile = (key: string, cfg: AppConfigPayload | null) => {
    const p = cfg?.llm?.profiles?.[key];
    if (!p) return;
    setProvider(p.provider);
    setBaseUrl(p.base_url);
    setModel(p.model);
    setMaxTokens(p.max_tokens ?? 4096);
    setApiKey("");
    setApiKeyVisible(false);
    setApiKeyPlaceholder(p.has_api_key ? `已配置 (${p.api_key_masked})` : "请输入 API Key");
  };

  useEffect(() => {
    if (!config) return;
    const active =
      config.llm.active_profile in config.llm.profiles
        ? config.llm.active_profile
        : "openai_default";
    profileNameRef.current = active;
    setProfileName(active);
    syncProfile(active, config);
  }, [config]);

  const handleProfileChange = (nextKey: string) => {
    profileNameRef.current = nextKey;
    setProfileName(nextKey);
    syncProfile(nextKey, config);
  };

  const handleApiKeyVisibilityChange = async (nextVisible: boolean) => {
    if (!nextVisible) {
      setApiKeyVisible(false);
      return;
    }
    const hasStoredKey = Boolean(config?.llm?.profiles?.[profileName]?.has_api_key);
    if (apiKey || !hasStoredKey) {
      setApiKeyVisible(true);
      return;
    }
    if (revealingKey) return;
    const requestedProfile = profileName;
    setRevealingKey(true);
    try {
      const res = await onRevealLlmKey(requestedProfile);
      if (profileNameRef.current !== requestedProfile) return;
      setApiKey(res.api_key);
      setApiKeyVisible(true);
    } catch (err) {
      if (profileNameRef.current !== requestedProfile) return;
      setFeedback(`获取密钥失败：${(err as Error).message}`);
      setApiKeyVisible(false);
    } finally {
      setRevealingKey(false);
    }
  };

  const handleSave = async () => {
    const clampedTokens = Math.min(32768, Math.max(512, Math.round(maxTokens || 4096)));
    setMaxTokens(clampedTokens);
    setSaving(true);
    try {
      await onSaveLlm({
        profile_name: profileName,
        provider,
        base_url: baseUrl,
        api_key: apiKey,
        model,
        max_tokens: clampedTokens,
        summary_detail_level: summaryDetailLevel,
      });
      setFeedback(`已保存并启用当前 AI 接口配置（Max Tokens=${clampedTokens}）。`);
    } catch (err) {
      setFeedback(`保存失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setFeedback("正在测试 API 连通性...");
    try {
      const res = await onTestLlm();
      setFeedback(`连接成功 (${res.provider} / ${res.model}): ${res.reply}`);
    } catch (err) {
      setFeedback((err as Error).message);
    } finally {
      setTesting(false);
    }
  };

  const handleFetchModels = async () => {
    const trimmedBaseUrl = baseUrl.trim();
    if (!trimmedBaseUrl) {
      setFeedback("请先填写 Base URL 再获取模型列表。");
      return;
    }
    if (!onFetchModels || fetchingModels) return;
    const requestedProfile = profileName;
    setFetchingModels(true);
    setFeedback("正在获取可用模型列表...");
    try {
      const res = await onFetchModels({
        profile_name: requestedProfile,
        provider,
        base_url: trimmedBaseUrl,
        api_key: apiKey,
      });
      if (profileNameRef.current !== requestedProfile) return;
      const list = Array.isArray(res.models) ? res.models : [];
      setModelsByProfile((prev) => ({ ...prev, [requestedProfile]: list }));
      if (list.length > 0) {
        if (!model.trim()) {
          setModel(list[0]);
        }
        setFeedback(`已获取 ${list.length} 个可用模型，可在「模型名称」中搜索或下拉选择。`);
      } else {
        setFeedback("接口已响应，但未返回模型列表，请直接手动输入模型名称。");
      }
    } catch (err) {
      if (profileNameRef.current !== requestedProfile) return;
      setFeedback((err as Error).message);
    } finally {
      setFetchingModels(false);
    }
  };

  const currentModels = modelsByProfile[profileName] || [];

  return (
    <Card title="AI 总结接口配置（OpenAI / Anthropic）">
      <div className="settings-form-grid">
        <div className="field-block">
          <span className="field-label">配置档位</span>
          <Select
            value={profileName}
            onChange={handleProfileChange}
            options={[
              { label: "OpenAI 兼容格式", value: "openai_default" },
              { label: "Anthropic 格式 (Claude)", value: "anthropic_default" },
            ]}
          />
        </div>

        <div className="field-block">
          <span className="field-label">协议类型</span>
          <Select
            value={provider}
            onChange={(val) => {
              setProvider(val as LLMProviderName);
              setModelsByProfile((prev) => ({ ...prev, [profileName]: [] }));
            }}
            options={[
              { label: "openai (/v1/chat/completions)", value: "openai" },
              { label: "anthropic (/v1/messages)", value: "anthropic" },
            ]}
          />
        </div>

        <div className="field-block">
          <span className="field-label">Base URL</span>
          <Input
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="https://api.openai.com/v1"
          />
        </div>

        <div className="field-block">
          <span className="field-label">API Key</span>
          <Input.Password
            value={apiKey}
            onChange={(e) => setApiKey(e.target.value)}
            placeholder={apiKeyPlaceholder}
            visibilityToggle={{
              visible: apiKeyVisible,
              onVisibleChange: handleApiKeyVisibilityChange,
            }}
          />
          <span className="field-hint">留空则保持原有密钥不变</span>
        </div>

        <div className="field-block">
          <span className="field-label">模型名称</span>
          <div className="llm-model-field-row">
            <div className="llm-model-select-wrap">
              <VirtualSearchSelect
                value={model}
                onChange={setModel}
                options={currentModels}
                loading={fetchingModels}
                placeholder="gpt-4o-mini / claude-3-5-sonnet-latest"
                ariaLabel="模型名称"
                emptyText="暂无已获取模型，可直接输入或点击右侧「获取模型」"
              />
            </div>
            <Button
              icon={<SyncOutlined spin={fetchingModels} />}
              loading={fetchingModels}
              onClick={handleFetchModels}
            >
              获取模型
            </Button>
          </div>
          <span className="field-hint">
            {currentModels.length > 0
              ? `已加载 ${currentModels.length} 个模型，支持下拉输入与搜索选择`
              : "支持直接输入，或填写 Base URL 与 Key 后点击「获取模型」"}
          </span>
        </div>

        <div className="field-block">
          <span className="field-label">单次最大输出（Max Tokens）</span>
          <InputNumber
            style={{ width: "100%" }}
            min={512}
            max={32768}
            step={256}
            value={maxTokens}
            onChange={(val) => setMaxTokens(typeof val === "number" ? val : 4096)}
          />
          <span className="field-hint">范围 512~32768；长会建议 4096~16384</span>
        </div>
      </div>

      <div className="settings-card-actions">
        <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={handleSave}>
          保存并启用
        </Button>
        <Button icon={<ApiOutlined />} loading={testing} onClick={handleTest}>
          测试连通性
        </Button>
      </div>

      {feedback && <div className="settings-feedback">{feedback}</div>}

      {onSaveIncrementalSettings && (
        <div className="settings-section">
          <div className="settings-section-title">
            <ClockCircleOutlined />
            <span>实时增量纪要触发策略</span>
          </div>
          <IncrementalTriggerFields
            intervalSeconds={
              config?.llm?.summary_interval_seconds ?? DEFAULT_INCREMENTAL_INTERVAL_SECONDS
            }
            minNewTurns={
              config?.llm?.summary_min_new_turns ?? DEFAULT_INCREMENTAL_MIN_NEW_TURNS
            }
            onSave={async (payload) => {
              await onSaveIncrementalSettings(payload);
            }}
          />
        </div>
      )}
    </Card>
  );
}
