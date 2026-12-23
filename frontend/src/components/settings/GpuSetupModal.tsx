import {
  CheckCircleOutlined,
  CheckOutlined,
  CloudDownloadOutlined,
  CopyOutlined,
  DownloadOutlined,
  ExclamationCircleOutlined,
  ReloadOutlined,
  RocketOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Collapse,
  Modal,
  Segmented,
  Space,
  Steps,
  Tag,
  Typography,
} from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { configApi } from "../../api/configApi";
import type {
  AppConfigPayload,
  DownloadProgressInfo,
  GpuRuntimeStatus,
} from "../../types/config";
import { copyText } from "../../utils/clipboard";
import { GpuManagedRuntimePanel } from "./GpuManagedRuntimePanel";
import { ModelDownloadProgress } from "./ModelDownloadProgress";

export interface GpuRuntimeController {
  status: GpuRuntimeStatus | null;
  installing: boolean;
  progress: DownloadProgressInfo | null;
  busy: boolean;
  refreshStatus: () => Promise<GpuRuntimeStatus>;
  updateLocation: (payload: { runtime_dir: string; reset_to_default?: boolean }) => Promise<unknown>;
  startInstall: (payload: {
    mirror: "cn" | "official";
    download_models: boolean;
    runtime_dir?: string;
  }) => Promise<unknown>;
  cancelInstall: () => Promise<unknown>;
  uninstall: () => Promise<unknown>;
}

interface GpuSetupModalProps {
  open: boolean;
  config: AppConfigPayload | null;
  gpuModelDownloading: boolean;
  gpuModelsStatusNote: string;
  gpuModelProgress?: DownloadProgressInfo | null;
  gpuRuntime?: GpuRuntimeController;
  onClose: () => void;
  onRefreshStatus: () => Promise<void>;
  onDownloadGpuModels: () => Promise<void>;
  onEnableGpuMode: () => Promise<void>;
  onNotifySuccess?: (msg: string) => void;
  onNotifyError?: (msg: string) => void;
}

export function GpuSetupModal({
  open,
  config,
  gpuModelDownloading,
  gpuModelsStatusNote,
  gpuModelProgress = null,
  gpuRuntime,
  onClose,
  onRefreshStatus,
  onDownloadGpuModels,
  onEnableGpuMode,
  onNotifySuccess,
  onNotifyError,
}: GpuSetupModalProps) {
  const [mirror, setMirror] = useState<"cn" | "official">("cn");
  const [checking, setChecking] = useState(false);
  const [switching, setSwitching] = useState(false);
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const caps = config?.capabilities;
  const gpuModels = config?.gpu_models;
  const setupInfo = config?.gpu_setup;
  const isFrozenDesktop = Boolean(caps?.is_frozen);
  const isManagedMode =
    isFrozenDesktop ||
    caps?.gpu_runtime_mode === "managed_runtime" ||
    Boolean(gpuRuntime?.status?.installed);
  const funasrInstalled = Boolean(
    caps?.funasr_installed || caps?.gpu_runtime_installed || gpuRuntime?.status?.installed,
  );
  const cudaReady = Boolean(
    (caps?.torch_installed && caps?.cuda_available) || gpuRuntime?.status?.cuda_available,
  );
  const depsReady = funasrInstalled && cudaReady;
  const modelsReady = Boolean(gpuModels?.all_ready);

  const installCommandsText = useMemo(() => {
    const cmds =
      mirror === "cn"
        ? setupInfo?.commands_cn || [
            "pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128",
            'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0" -i https://pypi.tuna.tsinghua.edu.cn/simple',
          ]
        : setupInfo?.commands_official || [
            "pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128",
            'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0"',
          ];
    const pyPath = setupInfo?.python_exe || "%USERPROFILE%\\.conda\\envs\\txhy-summary\\python.exe";
    return cmds.map((c) => c.replace(/^pip\s+/, `"${pyPath}" -m pip `)).join("\n");
  }, [mirror, setupInfo]);

  const currentStep = useMemo(() => {
    if (!depsReady) return 0;
    if (!modelsReady) return 1;
    return 2;
  }, [depsReady, modelsReady]);

  const handleDownloadScript = () => {
    const url = configApi.getGpuInstallScriptUrl(mirror, true);
    const link = document.createElement("a");
    link.href = url;
    link.download = "install_gpu.bat";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    onNotifySuccess?.("已开始下载 install_gpu.bat，请先关闭软件后双击运行它");
  };

  const handleCopyCommands = async () => {
    const ok = await copyText(installCommandsText);
    if (ok) {
      setCopied(true);
      if (copyTimerRef.current !== null) window.clearTimeout(copyTimerRef.current);
      copyTimerRef.current = window.setTimeout(() => setCopied(false), 2000);
      onNotifySuccess?.("已复制安装命令");
    } else {
      onNotifyError?.("复制失败，请手动选中复制");
    }
  };

  const handleRefresh = async () => {
    setChecking(true);
    try {
      await onRefreshStatus();
      await gpuRuntime?.refreshStatus();
      onNotifySuccess?.("已刷新本机独显与大模型状态");
    } catch (err) {
      onNotifyError?.(`刷新检测失败：${(err as Error).message}`);
    } finally {
      setChecking(false);
    }
  };

  const handleEnable = async () => {
    setSwitching(true);
    try {
      await onEnableGpuMode();
      onClose();
    } catch (err) {
      onNotifyError?.((err as Error).message);
    } finally {
      setSwitching(false);
    }
  };

  const gpuCardLabel = caps?.cuda_available
    ? `CUDA 就绪：${caps.gpu_name || "NVIDIA GPU"}`
    : caps?.nvidia_gpu_detected
      ? `检测到显卡：${caps.hardware_gpu_name || "NVIDIA GPU"}`
      : "未读取到显卡信息（有 N 卡仍可安装）";

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={680}
      title={
        <Space size={8}>
          <RocketOutlined style={{ color: "var(--brand-primary)" }} />
          <span>独显大模型 (GPU) 一键安装与下载向导</span>
        </Space>
      }
      footer={
        <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
          <Button onClick={onClose}>继续使用 CPU 模式</Button>
          <Space wrap>
            <Button icon={<ReloadOutlined />} loading={checking} onClick={handleRefresh}>
              重新检测环境
            </Button>
            <Button
              type="primary"
              icon={<RocketOutlined />}
              disabled={!funasrInstalled}
              loading={switching}
              onClick={handleEnable}
            >
              立即启用独显模式
            </Button>
          </Space>
        </Space>
      }
    >
      <Space orientation="vertical" size={14} style={{ width: "100%" }}>
        <Alert
          type={depsReady && modelsReady ? "success" : "info"}
          showIcon
          title={
            depsReady && modelsReady
              ? "恭喜！你的电脑已完成独显大模型全部准备，点击右下角「立即启用独显模式」即可使用。"
              : funasrInstalled
                ? "运行环境已就绪：点击下方按钮即可直接下载独显大模型权重"
                : isFrozenDesktop
                  ? "桌面端按需安装：点击下方按钮即可下载安装独立 GPU 运行模块"
                  : "安装教程：按下方 3 步操作即可启用独显大模型模式"
          }
          description={
            depsReady && modelsReady ? undefined : funasrInstalled ? (
              <span>
                点击下方 <strong>「一键下载独显大模型权重」</strong> 等待缓存完成，即可在独显模式下秒开使用。
              </span>
            ) : isFrozenDesktop ? (
              <span>
                独立模块将安装在独立可写目录（免 Conda、免管理员权限，升级主程序不会丢失）；首次安装约需下载 2.5~4 GB，建议预留 8 GB 可用磁盘空间。
              </span>
            ) : (
              <span>
                ① 点击下方 <strong>「下载一键安装脚本」</strong> → ② <strong>关闭当前软件窗口</strong> 后双击运行{" "}
                <code>install_gpu.bat</code> → ③ 重启软件并在本窗口点击 <strong>「重新检测环境」</strong> 启用。
              </span>
            )
          }
        />

        <div className="gpu-check-grid">
          <div className="gpu-check-item">
            <span className="field-label">1. NVIDIA 独立显卡</span>
            <Tag
              color={caps?.cuda_available || caps?.nvidia_gpu_detected ? "success" : "warning"}
              icon={
                caps?.cuda_available || caps?.nvidia_gpu_detected ? (
                  <CheckCircleOutlined />
                ) : (
                  <ExclamationCircleOutlined />
                )
              }
            >
              {gpuCardLabel}
            </Tag>
          </div>
          <div className="gpu-check-item">
            <span className="field-label">2. PyTorch CUDA 加速</span>
            <Tag
              color={cudaReady ? "success" : caps?.torch_installed ? "warning" : "error"}
              icon={cudaReady ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}
            >
              {cudaReady
                ? "已安装 (CUDA 可用)"
                : caps?.torch_installed
                  ? "已装 Torch 但非 CUDA 版"
                  : "未安装"}
            </Tag>
          </div>
          <div className="gpu-check-item">
            <span className="field-label">3. FunASR + ModelScope</span>
            <Tag
              color={funasrInstalled ? "success" : "error"}
              icon={funasrInstalled ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}
            >
              {funasrInstalled ? "已安装" : "未安装"}
            </Tag>
          </div>
          <div className="gpu-check-item">
            <span className="field-label">4. 独显大模型权重</span>
            <Tag
              color={modelsReady ? "success" : "warning"}
              icon={modelsReady ? <CheckCircleOutlined /> : <ExclamationCircleOutlined />}
            >
              {modelsReady ? "已缓存就绪" : "未缓存（Paraformer-zh / CAM++）"}
            </Tag>
          </div>
        </div>

        <Steps
          size="small"
          current={currentStep}
          items={[
            { title: "安装 GPU 运行环境" },
            { title: "下载独显大模型权重" },
            { title: "切换并启用独显模式" },
          ]}
        />

        {isManagedMode && gpuRuntime && (
          <GpuManagedRuntimePanel
            status={gpuRuntime.status}
            installing={gpuRuntime.installing}
            progress={gpuRuntime.progress}
            busy={gpuRuntime.busy}
            mirror={mirror}
            onChangeMirror={setMirror}
            onUpdateLocation={gpuRuntime.updateLocation}
            onInstall={gpuRuntime.startInstall}
            onCancel={gpuRuntime.cancelInstall}
            onUninstall={gpuRuntime.uninstall}
            onNotifySuccess={onNotifySuccess}
            onNotifyError={onNotifyError}
          />
        )}

        {!depsReady && !isManagedMode && (
          <div className="gpu-wizard-box">
            <div className="gpu-wizard-header">
              <strong>小白傻瓜式 3 步安装（无需敲命令）</strong>
              <Segmented
                size="small"
                value={mirror}
                onChange={(v) => setMirror(v as "cn" | "official")}
                options={[
                  { label: "国内加速源（推荐）", value: "cn" },
                  { label: "官方源", value: "official" },
                ]}
              />
            </div>
            <Typography.Paragraph style={{ marginBottom: 10, fontSize: 13 }}>
              <div>① 点击下方按钮下载一键脚本（或直接双击项目目录里的 <code>install_gpu.bat</code>）；</div>
              <div>② <strong>先关闭当前软件黑框窗口</strong>，再双击运行 <code>install_gpu.bat</code> 等待自动装完；</div>
              <div>③ 重新双击 <code>start.bat</code> 启动软件，再点右下角「重新检测环境」即可切换。</div>
            </Typography.Paragraph>
            <Space wrap>
              <Button type="primary" icon={<DownloadOutlined />} onClick={handleDownloadScript}>
                下载一键安装脚本 (install_gpu.bat)
              </Button>
            </Space>

            <Collapse
              ghost
              size="small"
              style={{ marginTop: 8 }}
              items={[
                {
                  key: "manual_cmd",
                  label: "习惯手动执行终端命令？点此展开安装命令",
                  children: (
                    <div className="mcp-code-wrap">
                      <div className="mcp-code-header">
                        <span>在终端依次运行（已自动适配当前 Python 路径）</span>
                        <Button
                          size="small"
                          icon={copied ? <CheckOutlined /> : <CopyOutlined />}
                          onClick={handleCopyCommands}
                        >
                          {copied ? "复制成功" : "复制命令"}
                        </Button>
                      </div>
                      <pre className="mcp-code-block">{installCommandsText}</pre>
                    </div>
                  ),
                },
              ]}
            />
          </div>
        )}

        {funasrInstalled && !modelsReady && (
          <div className="gpu-wizard-box">
            <Space orientation="vertical" size={8} style={{ width: "100%" }}>
              <strong>框架已就绪，可直接点击下方按钮在界面内预下载独显大模型权重</strong>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                包含语音转文字大模型（Paraformer-zh）、标点恢复模型（ct-punc）与说话人声纹大模型（CAM++），下载后首次开会即可秒开。
              </Typography.Text>
              <Space wrap>
                <Button
                  type="primary"
                  icon={<CloudDownloadOutlined />}
                  loading={gpuModelDownloading}
                  onClick={() => onDownloadGpuModels().catch((err) => onNotifyError?.(err.message))}
                >
                  {gpuModelDownloading ? "正在后台下载独显模型..." : "一键下载独显大模型权重"}
                </Button>
                {!gpuModelDownloading && !gpuModelProgress?.active && gpuModelsStatusNote && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {gpuModelsStatusNote}
                  </Typography.Text>
                )}
              </Space>
              <ModelDownloadProgress
                downloading={gpuModelDownloading}
                progress={gpuModelProgress}
                fallbackText={gpuModelsStatusNote}
              />
            </Space>
          </div>
        )}
      </Space>
    </Modal>
  );
}
