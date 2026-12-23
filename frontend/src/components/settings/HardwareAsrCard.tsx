import { CloudDownloadOutlined, RocketOutlined, SaveOutlined } from "@ant-design/icons";
import { Button, Card, Checkbox, Input, Select, Space, Typography } from "antd";
import { useEffect, useState } from "react";
import type {
  AppConfigPayload,
  ASRProviderName,
  DownloadProgressInfo,
  RuntimeMode,
} from "../../types/config";
import { ModelDownloadProgress } from "./ModelDownloadProgress";

interface HardwareAsrCardProps {
  config: AppConfigPayload | null;
  modelsStatusNote: string;
  modelDownloading: boolean;
  modelProgress?: DownloadProgressInfo | null;
  gpuModelsStatusNote?: string;
  gpuModelDownloading?: boolean;
  gpuModelProgress?: DownloadProgressInfo | null;
  onSwitchRuntimeMode: (mode: RuntimeMode) => Promise<boolean | void>;
  onUpdatePowerThreads: (threads: number) => Promise<void>;
  onDownloadModels: () => Promise<void>;
  onDownloadGpuModels?: () => Promise<void>;
  onOpenGpuSetup?: () => void;
  onSaveAsr: (payload: {
    provider: ASRProviderName;
    device: string;
    language: string;
    enable_speech_gate: boolean;
    hotwords: string;
  }) => Promise<void>;
}

export function HardwareAsrCard(props: HardwareAsrCardProps) {
  const {
    config,
    modelsStatusNote,
    modelDownloading,
    modelProgress = null,
    gpuModelsStatusNote = "",
    gpuModelDownloading = false,
    gpuModelProgress = null,
    onSwitchRuntimeMode,
    onUpdatePowerThreads,
    onDownloadModels,
    onDownloadGpuModels,
    onOpenGpuSetup,
    onSaveAsr,
  } = props;

  const [cpuThreads, setCpuThreads] = useState<number>(1);
  const [asrProvider, setAsrProvider] = useState<ASRProviderName>("sherpa_onnx");
  const [asrDevice, setAsrDevice] = useState<string>("cpu");
  const [hotwords, setHotwords] = useState<string>("");
  const [enableSpeechGate, setEnableSpeechGate] = useState<boolean>(true);
  const [powerFeedback, setPowerFeedback] = useState<string>("");
  const [asrFeedback, setAsrFeedback] = useState<string>("");
  const [savingAsr, setSavingAsr] = useState(false);

  useEffect(() => {
    if (!config) return;
    const tVal = config.asr.sherpa_num_threads ?? 1;
    setCpuThreads([1, 2, 4].includes(tVal) ? tVal : 1);
    setAsrProvider(config.asr.provider);
    setAsrDevice(config.asr.device);
    setHotwords(config.asr.hotwords || "");
    setEnableSpeechGate(config.asr.enable_speech_gate !== false);
  }, [config]);

  const mode = config?.runtime_mode || "light_cpu";
  const caps = config?.capabilities;
  const models = config?.models;
  const isFrozenDesktop = Boolean(caps?.is_frozen);
  const isMacOS = caps?.platform === "darwin" || caps?.cuda_supported === false;

  const gpuReady = Boolean(caps?.funasr_installed || caps?.gpu_runtime_installed);
  const gpuInfo = caps
    ? isMacOS
      ? "macOS 平台请使用「通用无独显模式 (CPU ONNX)」或云端 ASR（Apple Silicon 原生高速运行）"
      : caps.gpu_runtime_mode === "managed_runtime" && caps.cuda_available
        ? `独立 GPU 模块已就绪：${caps.gpu_name || "NVIDIA GPU"}（CUDA 可用）`
        : caps.cuda_available
          ? `检测到独立显卡：${caps.gpu_name}（CUDA 可用）`
          : isFrozenDesktop && !gpuReady
            ? "桌面端尚未安装独立 GPU 运行模块，点击「独显一键安装向导」即可按需下载安装"
            : caps.nvidia_gpu_detected
              ? `检测到 NVIDIA 显卡：${caps.hardware_gpu_name || "NVIDIA GPU"}（需先按安装向导补装 CUDA 与 FunASR 依赖）`
              : "当前未检测到可用 CUDA 独显或未安装 GPU 依赖（通用无独显模式可直接运行）"
    : "";

  const gpuModelsSummary = config?.gpu_models
    ? `独显大模型缓存：${config.gpu_models.asr_ready ? "Paraformer 已就绪" : "Paraformer 未缓存"} ｜ ${
        config.gpu_models.speaker_ready ? "CAM++ 已就绪" : "CAM++ 未缓存"
      }`
    : "";

  const modelsSummary = models
    ? `离线 ONNX 状态：${models.asr_ready ? "ASR模型已就绪" : "ASR模型未下载"} ｜ ${
        models.speaker_ready ? "声纹模型已就绪" : "声纹模型未下载"
      } ｜ ${models.vad_ready ? "防提示音人声检测已就绪" : "防提示音模型未下载"}`
    : "";

  const handleModeClick = async (nextMode: RuntimeMode) => {
    try {
      const switched = await onSwitchRuntimeMode(nextMode);
      if (switched === false) {
        setAsrFeedback("尚未安装独显模块，请先在安装向导中完成安装后再切换。");
        return;
      }
      setAsrFeedback(
        `已切换为：${
          nextMode === "gpu_large" ? "独立显卡大模型模式 (FunASR)" : "通用无独显模式 (sherpa-onnx)"
        }`,
      );
    } catch (err) {
      setAsrFeedback(`切换模式失败：${(err as Error).message}`);
    }
  };

  const handlePowerChange = async (val: number) => {
    setCpuThreads(val);
    try {
      await onUpdatePowerThreads(val);
      setPowerFeedback(`已切换为 ${val} 线程推理模式（立即生效）。`);
    } catch (err) {
      setPowerFeedback(`切换失败：${(err as Error).message}`);
    }
  };

  const handleSaveAsr = async () => {
    if (asrProvider === "funasr" && !gpuReady) {
      setAsrFeedback("尚未安装独显大模型运行环境，请先点击「独显一键安装向导」完成安装。");
      onOpenGpuSetup?.();
      return;
    }
    setSavingAsr(true);
    try {
      await onSaveAsr({
        provider: asrProvider,
        device: asrDevice,
        language: config?.asr.language || "zh_en",
        enable_speech_gate: enableSpeechGate,
        hotwords,
      });
      setAsrFeedback("ASR 与防提示音设置已更新。");
    } catch (err) {
      setAsrFeedback(`保存失败：${(err as Error).message}`);
    } finally {
      setSavingAsr(false);
    }
  };

  return (
    <Card title="硬件运行模式、离线模型与语音转文字 (ASR)">
      <div className="settings-section">
        <div className="settings-section-title">运行模式</div>
        <div className="mode-card-grid">
          <button
            type="button"
            className={`mode-select-card ${mode === "light_cpu" ? "active" : ""}`}
            onClick={() => handleModeClick("light_cpu")}
          >
            <strong>通用无独显模式 (CPU)</strong>
            <Typography.Text type="secondary" style={{ fontSize: 11 }}>
              sherpa-onnx SenseVoice + ERes2NetV2 ONNX，无需显卡，任意电脑直接运行
            </Typography.Text>
          </button>
          {!isMacOS && (
            <button
              type="button"
              className={`mode-select-card ${mode === "gpu_large" ? "active" : ""}`}
              onClick={() => handleModeClick("gpu_large")}
            >
              <strong>独立显卡大模型模式 (GPU)</strong>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                FunASR Paraformer-zh + CAM++ CUDA，独显电脑高精度加速
              </Typography.Text>
            </button>
          )}
        </div>

        {caps && (
          <Space wrap size={8} style={{ marginTop: 10 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              当前模式：{mode === "gpu_large" ? "独立显卡大模型模式" : "通用无独显模式"} ｜ {gpuInfo}
            </Typography.Text>
            {!isMacOS && onOpenGpuSetup && (
              <Button size="small" icon={<RocketOutlined />} onClick={onOpenGpuSetup}>
                {gpuReady ? "独显模型管理" : "独显一键安装向导"}
              </Button>
            )}
            {!isMacOS && gpuReady && onDownloadGpuModels && !config?.gpu_models?.all_ready && (
              <Button
                size="small"
                type="primary"
                ghost
                icon={<CloudDownloadOutlined />}
                loading={gpuModelDownloading}
                onClick={() => onDownloadGpuModels().catch((err) => setAsrFeedback(err.message))}
              >
                一键下载独显大模型
              </Button>
            )}
          </Space>
        )}
        {(gpuModelDownloading || gpuModelProgress?.active || gpuModelProgress?.phase === "failed") ? (
          <ModelDownloadProgress
            downloading={gpuModelDownloading}
            progress={gpuModelProgress}
            fallbackText={gpuModelsStatusNote}
            compact
          />
        ) : (
          (gpuModelsStatusNote || gpuModelsSummary) && (
            <Typography.Paragraph type="secondary" style={{ marginTop: 6, marginBottom: 0, fontSize: 12 }}>
              {gpuModelsStatusNote || gpuModelsSummary}
            </Typography.Paragraph>
          )
        )}
      </div>

      <div className="settings-section">
        <div className="settings-section-title">离线模型与功耗</div>
        <div className="settings-form-grid">
          <div className="field-block">
            <span className="field-label">CPU 功耗与推理线程</span>
            <Select
              value={cpuThreads}
              onChange={handlePowerChange}
              options={[
                { label: "1 线程 · 低功耗防发热（推荐，散热最友好）", value: 1 },
                { label: "2 线程 · 均衡模式", value: 2 },
                { label: "4 线程 · 极速并发（CPU 负载较高）", value: 4 },
              ]}
            />
            <span className="field-hint">降低发热推荐「1 线程低功耗」，几乎零延迟差异</span>
          </div>

          <div className="field-block">
            <span className="field-label">离线 ONNX 模型</span>
            <Button
              block
              icon={<CloudDownloadOutlined />}
              loading={modelDownloading}
              onClick={() => onDownloadModels().catch((err) => setAsrFeedback(err.message))}
            >
              {modelDownloading ? "正在下载离线 ONNX 模型..." : "检测并下载离线 ONNX 模型"}
            </Button>
            {modelDownloading || modelProgress?.active || modelProgress?.phase === "failed" ? (
              <ModelDownloadProgress
                downloading={modelDownloading}
                progress={modelProgress}
                fallbackText={modelsStatusNote}
                compact
              />
            ) : (
              <span className="field-hint">{modelsStatusNote || modelsSummary}</span>
            )}
          </div>
        </div>

        {powerFeedback && <div className="settings-feedback">{powerFeedback}</div>}
      </div>

      <div className="settings-section">
        <div className="settings-section-title">语音识别 (ASR)</div>
        <div className="settings-form-grid">
          <div className="field-block">
            <span className="field-label">ASR 引擎</span>
            <Select
              value={asrProvider}
              onChange={(val) => setAsrProvider(val as ASRProviderName)}
              options={[
                { label: "通用无显卡 ONNX (sherpa-onnx SenseVoice)", value: "sherpa_onnx" },
                {
                  label: gpuReady
                    ? "独显大模型 (FunASR Paraformer-zh)"
                    : "独显大模型 (FunASR Paraformer-zh，需先安装)",
                  value: "funasr",
                },
                { label: "云端 OpenAI 兼容 ASR", value: "openai" },
              ]}
            />
          </div>

          <div className="field-block">
            <span className="field-label">推理设备</span>
            <Select
              value={asrDevice}
              onChange={setAsrDevice}
              options={[
                { label: "CPU (通用)", value: "cpu" },
                { label: "NVIDIA GPU (cuda:0)", value: "cuda:0" },
              ]}
            />
          </div>

          <div className="field-block" style={{ gridColumn: "1 / -1" }}>
            <span className="field-label">热词</span>
            <Input
              value={hotwords}
              onChange={(e) => setHotwords(e.target.value)}
              placeholder="例如：会议纪要 项目复盘 声纹识别"
            />
            <span className="field-hint">空格分隔，提升专有名词识别准确率</span>
          </div>
        </div>

        <div style={{ marginTop: 12 }}>
          <Checkbox
            checked={enableSpeechGate}
            onChange={(e) => setEnableSpeechGate(e.target.checked)}
          >
            拦截系统提示音与非人声噪声（Silero VAD 人声门控）
          </Checkbox>
        </div>
      </div>

      <div className="settings-card-actions">
        <Button type="primary" icon={<SaveOutlined />} loading={savingAsr} onClick={handleSaveAsr}>
          保存 ASR 设置
        </Button>
      </div>
      {asrFeedback && <div className="settings-feedback">{asrFeedback}</div>}
    </Card>
  );
}
