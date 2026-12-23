import {
  CloudDownloadOutlined,
  DeleteOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  StopOutlined,
} from "@ant-design/icons";
import {
  Alert,
  Button,
  Checkbox,
  Collapse,
  Input,
  Popconfirm,
  Segmented,
  Space,
  Tag,
  Typography,
} from "antd";
import { useEffect, useState } from "react";
import { configApi } from "../../api/configApi";
import type { DownloadProgressInfo, GpuRuntimeStatus } from "../../types/config";
import { formatBytes } from "../../utils/format";
import { ModelDownloadProgress } from "./ModelDownloadProgress";

export interface GpuManagedRuntimePanelProps {
  status: GpuRuntimeStatus | null;
  installing: boolean;
  progress: DownloadProgressInfo | null;
  busy: boolean;
  mirror: "cn" | "official";
  onChangeMirror: (mirror: "cn" | "official") => void;
  onUpdateLocation: (payload: { runtime_dir: string; reset_to_default?: boolean }) => Promise<unknown>;
  onInstall: (payload: {
    mirror: "cn" | "official";
    download_models: boolean;
    runtime_dir?: string;
  }) => Promise<unknown>;
  onCancel: () => Promise<unknown>;
  onUninstall: () => Promise<unknown>;
  onNotifySuccess?: (msg: string) => void;
  onNotifyError?: (msg: string) => void;
}

export function GpuManagedRuntimePanel({
  status,
  installing,
  progress,
  busy,
  mirror,
  onChangeMirror,
  onUpdateLocation,
  onInstall,
  onCancel,
  onUninstall,
  onNotifySuccess,
  onNotifyError,
}: GpuManagedRuntimePanelProps) {
  const [downloadModels, setDownloadModels] = useState(true);
  const [dirDraft, setDirDraft] = useState("");
  const [browsing, setBrowsing] = useState(false);

  useEffect(() => {
    if (status?.runtime_dir) {
      setDirDraft(status.runtime_dir);
    }
  }, [status?.runtime_dir]);

  const installed = Boolean(status?.installed);
  const freeLabel =
    typeof status?.free_bytes === "number" ? `可用 ${formatBytes(status.free_bytes)}` : "";
  const diskLow =
    typeof status?.free_bytes === "number" &&
    typeof status?.min_required_bytes === "number" &&
    status.free_bytes < status.min_required_bytes;
  const warnings = status?.path_warnings || [];
  const logTail = status?.log_tail || [];

  const handleBrowse = async () => {
    setBrowsing(true);
    try {
      const res = await configApi.browseStorageDirectory(dirDraft || status?.runtime_dir || "");
      if (!res.cancelled && res.path) {
        setDirDraft(res.path);
        await onUpdateLocation({ runtime_dir: res.path });
        onNotifySuccess?.(`已更新独显模块安装目录：${res.path}`);
      }
    } catch (err) {
      onNotifyError?.(`选择目录失败：${(err as Error).message}`);
    } finally {
      setBrowsing(false);
    }
  };

  const handleResetDir = async () => {
    try {
      await onUpdateLocation({ runtime_dir: "", reset_to_default: true });
      onNotifySuccess?.("已恢复默认安装目录");
    } catch (err) {
      onNotifyError?.((err as Error).message);
    }
  };

  const handleInstall = async () => {
    try {
      await onInstall({
        mirror,
        download_models: downloadModels,
        runtime_dir: dirDraft.trim() || undefined,
      });
      onNotifySuccess?.("已开始后台下载并安装独立 GPU 运行模块");
    } catch (err) {
      onNotifyError?.(`启动安装失败：${(err as Error).message}`);
    }
  };

  const handleCancel = async () => {
    try {
      await onCancel();
      onNotifySuccess?.("已请求取消安装");
    } catch (err) {
      onNotifyError?.((err as Error).message);
    }
  };

  const handleUninstall = async () => {
    try {
      await onUninstall();
      onNotifySuccess?.("已卸载独立 GPU 运行模块并释放磁盘空间");
    } catch (err) {
      onNotifyError?.(`卸载失败：${(err as Error).message}`);
    }
  };

  return (
    <div className="gpu-wizard-box" data-testid="gpu-managed-runtime-panel">
      <div className="gpu-wizard-header">
        <strong>{installed ? "独立 GPU 运行模块管理" : "一键下载安装独立 GPU 运行模块"}</strong>
        <Segmented
          size="small"
          disabled={installing}
          value={mirror}
          onChange={(v) => onChangeMirror(v as "cn" | "official")}
          options={[
            { label: "国内加速源（推荐）", value: "cn" },
            { label: "官方源", value: "official" },
          ]}
        />
      </div>

      <Space orientation="vertical" size={10} style={{ width: "100%", marginTop: 8 }}>
        <div>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
            <span className="field-label">安装目录（独立于主程序，升级软件不丢失）</span>
            {freeLabel && <Tag color={diskLow ? "error" : "default"}>{freeLabel}</Tag>}
          </div>
          <Space.Compact style={{ width: "100%" }}>
            <Input
              value={dirDraft}
              disabled={installing || installed}
              onChange={(e) => setDirDraft(e.target.value)}
              placeholder="默认位于数据目录下 gpu_runtime"
            />
            <Button
              icon={<FolderOpenOutlined />}
              loading={browsing}
              disabled={installing || installed}
              onClick={handleBrowse}
            >
              选择目录
            </Button>
            {status?.is_custom_dir && !installed && !installing && (
              <Button onClick={handleResetDir}>恢复默认</Button>
            )}
          </Space.Compact>
        </div>

        {warnings.length > 0 && !installed && (
          <Alert
            type={diskLow ? "error" : "warning"}
            showIcon
            title="路径与磁盘提示"
            description={warnings.join(" ")}
          />
        )}

        {installed && status?.warning_message && (
          <Alert type="warning" showIcon title={status.warning_message} />
        )}

        {installed && (
          <Space wrap size={6}>
            {status?.python_version && <Tag>Python {status.python_version}</Tag>}
            {status?.torch_version && <Tag color="blue">PyTorch {status.torch_version}</Tag>}
            {status?.cuda_version && <Tag color="green">CUDA {status.cuda_version}</Tag>}
            {status?.compute_capability && <Tag>算力 {status.compute_capability}</Tag>}
            {status?.worker_running && <Tag color="processing">推理进程运行中</Tag>}
          </Space>
        )}

        {!installing && (
          <Checkbox
            checked={downloadModels}
            onChange={(e) => setDownloadModels(e.target.checked)}
          >
            同时下载独显大模型权重（Paraformer-zh + ct-punc + CAM++）
          </Checkbox>
        )}

        <Space wrap>
          {installing ? (
            <Button danger icon={<StopOutlined />} loading={busy} onClick={handleCancel}>
              取消安装
            </Button>
          ) : installed ? (
            <>
              <Button
                icon={<ReloadOutlined />}
                loading={busy}
                onClick={handleInstall}
              >
                修复 / 重装模块
              </Button>
              <Popconfirm
                title="确认卸载独立 GPU 运行模块？"
                description="将删除该目录下的独立 Python、PyTorch 与模型缓存并自动切回 CPU 模式。"
                okText="确认卸载"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={handleUninstall}
              >
                <Button danger icon={<DeleteOutlined />} loading={busy}>
                  卸载释放空间
                </Button>
              </Popconfirm>
            </>
          ) : (
            <Button
              type="primary"
              icon={<CloudDownloadOutlined />}
              disabled={diskLow}
              loading={busy}
              onClick={handleInstall}
            >
              一键安装独显模块
            </Button>
          )}
        </Space>

        {(installing || progress?.active || progress?.phase === "failed") && (
          <ModelDownloadProgress
            downloading={installing}
            progress={progress}
            fallbackText={status?.stage_message || status?.last_error || ""}
          />
        )}

        {!installing && status?.last_error && progress?.phase !== "failed" && (
          <Typography.Text type="danger" style={{ fontSize: 12 }}>
            {status.last_error}
          </Typography.Text>
        )}

        {logTail.length > 0 && (
          <Collapse
            ghost
            size="small"
            items={[
              {
                key: "install_log",
                label: `查看安装日志（最近 ${logTail.length} 行）`,
                children: (
                  <pre className="mcp-code-block" style={{ maxHeight: 180, overflow: "auto" }}>
                    {logTail.join("\n")}
                  </pre>
                ),
              },
            ]}
          />
        )}
      </Space>
    </div>
  );
}
