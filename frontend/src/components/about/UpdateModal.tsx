import { CheckCircleFilled, CloudDownloadOutlined, ExclamationCircleFilled, LoadingOutlined } from "@ant-design/icons";
import { Alert, Button, Modal, Progress, Space, Spin, Typography } from "antd";
import type { ReactNode } from "react";
import type { UpdateViewState } from "../../types/update";
import { formatBytes, formatDateTime, formatSpeed } from "../../utils/format";
import { MarkdownView } from "../common/MarkdownView";

const { Text, Title } = Typography;

interface UpdateModalProps {
  open: boolean;
  state: UpdateViewState;
  isDesktop: boolean;
  onClose: () => void;
  onRetry: () => void;
  onDownload: () => void;
  onUpdateAndRestart?: () => void;
  onSkipVersion?: (version: string) => void;
  onBackground: () => void;
  onInstall: () => void;
  onOpenExternal: (url: string) => void;
}

function ReleaseNotesBlock({ notes }: { notes: string }) {
  if (!notes.trim()) return null;
  return (
    <div className="update-notes" aria-label="新版本更新说明">
      <MarkdownView markdown={notes} />
    </div>
  );
}

export function UpdateModal({
  open,
  state,
  isDesktop,
  onClose,
  onRetry,
  onDownload,
  onUpdateAndRestart,
  onSkipVersion,
  onBackground,
  onInstall,
  onOpenExternal,
}: UpdateModalProps) {
  const manualUrl = state.assetUrl || state.releaseUrl;
  const canAutoInstall = isDesktop && state.canAutoInstall;
  let body: ReactNode = null;
  let footer: ReactNode[] = [];

  switch (state.phase) {
    case "checking":
    case "idle":
      body = (
        <div className="update-center">
          <Spin indicator={<LoadingOutlined spin />} />
          <Text type="secondary">正在检查更新…</Text>
        </div>
      );
      footer = [
        <Button key="close" onClick={onClose}>
          关闭
        </Button>,
      ];
      break;
    case "latest":
      body = (
        <div className="update-center">
          <CheckCircleFilled className="update-icon-success" />
          <Title level={5}>当前已是最新版本</Title>
          <Text type="secondary">v{state.currentVersion || state.latestVersion}</Text>
        </div>
      );
      footer = [
        <Button key="ok" type="primary" onClick={onClose}>
          好的
        </Button>,
      ];
      break;
    case "error":
      body = (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Alert type="error" showIcon title="更新失败" description={state.error || "未知错误"} />
          {state.latestVersion ? <ReleaseNotesBlock notes={state.releaseNotes} /> : null}
        </Space>
      );
      footer = [
        <Button key="close" onClick={onClose}>
          关闭
        </Button>,
        manualUrl ? (
          <Button key="manual" onClick={() => onOpenExternal(state.releaseUrl || manualUrl)}>
            前往发布页
          </Button>
        ) : null,
        <Button key="retry" type="primary" onClick={state.latestVersion && canAutoInstall ? onDownload : onRetry}>
          重试
        </Button>,
      ].filter(Boolean) as ReactNode[];
      break;
    case "available":
      body = (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <div className="update-version-row">
            <Text type="secondary">v{state.currentVersion}</Text>
            <Text type="secondary">→</Text>
            <Text strong className="update-version-new">
              v{state.latestVersion}
            </Text>
          </div>
          <Text type="secondary" className="update-meta">
            {state.publishedAt ? `发布于 ${formatDateTime(state.publishedAt)}` : ""}
            {state.assetSize > 0 ? `　安装包 ${formatBytes(state.assetSize)}` : ""}
          </Text>
          <ReleaseNotesBlock notes={state.releaseNotes} />
          {!canAutoInstall ? (
            <Alert
              type="info"
              showIcon
              title={isDesktop ? "该版本暂不支持应用内自动安装，请前往发布页下载安装包。" : "浏览器模式请前往发布页下载最新安装包。"}
            />
          ) : null}
        </Space>
      );
      footer = canAutoInstall
        ? [
            onSkipVersion && state.latestVersion ? (
              <Button key="skip" type="text" onClick={() => onSkipVersion(state.latestVersion)}>
                跳过此版本
              </Button>
            ) : null,
            <Button key="later" onClick={onClose}>
              稍后提醒
            </Button>,
            <Button
              key="download"
              type="primary"
              icon={<CloudDownloadOutlined />}
              onClick={onUpdateAndRestart ?? onDownload}
            >
              立即更新并重启
            </Button>,
          ].filter(Boolean) as ReactNode[]
        : [
            onSkipVersion && state.latestVersion ? (
              <Button key="skip" type="text" onClick={() => onSkipVersion(state.latestVersion)}>
                跳过此版本
              </Button>
            ) : null,
            <Button key="later" onClick={onClose}>
              稍后
            </Button>,
            <Button
              key="manual"
              type="primary"
              disabled={!manualUrl}
              onClick={() => onOpenExternal(state.releaseUrl || manualUrl)}
            >
              前往下载页
            </Button>,
          ].filter(Boolean) as ReactNode[];
      break;
    case "downloading": {
      const speed = formatSpeed(state.speedBps);
      body = (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Text>正在下载 v{state.latestVersion} 安装包…</Text>
          <Progress percent={Math.floor(state.percent)} status="active" aria-label="更新下载进度" />
          <Text type="secondary" className="update-meta">
            {formatBytes(state.downloadedBytes)} / {formatBytes(state.totalBytes)}
            {speed ? `　${speed}` : ""}
          </Text>
        </Space>
      );
      footer = [
        <Button key="bg" onClick={onBackground}>
          后台下载
        </Button>,
      ];
      break;
    }
    case "downloaded":
      body = (
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <div className="update-center">
            <CheckCircleFilled className="update-icon-success" />
            <Title level={5}>v{state.latestVersion} 已准备就绪</Title>
            <Text type="secondary">
              {state.cached ? "检测到已下载并校验通过的安装包，" : ""}点击「立即安装」后应用将自动退出并静默完成升级，随后自动重新启动。
            </Text>
          </div>
          {state.error ? <Alert type="warning" showIcon title={state.error} /> : null}
          <Alert
            type="warning"
            showIcon
            icon={<ExclamationCircleFilled />}
            title="安装前请确认当前没有正在进行的会议监听，未保存的内容可能丢失。"
          />
        </Space>
      );
      footer = [
        <Button key="later" onClick={onClose}>
          稍后安装
        </Button>,
        <Button key="install" type="primary" onClick={onInstall}>
          立即安装
        </Button>,
      ];
      break;
    case "installing":
      body = (
        <div className="update-center">
          <Spin indicator={<LoadingOutlined spin />} />
          <Text>正在启动安装程序，应用即将退出完成升级…</Text>
          <Text type="secondary">如弹出管理员权限确认，请选择「是」。</Text>
        </div>
      );
      footer = [];
      break;
    default:
      break;
  }

  const title =
    state.phase === "available" || state.phase === "downloading" || state.phase === "downloaded"
      ? `发现新版本 v${state.latestVersion}`
      : "检查更新";

  return (
    <Modal
      open={open}
      title={title}
      onCancel={onClose}
      footer={footer}
      mask={{ closable: state.phase !== "installing" }}
      closable={state.phase !== "installing"}
      width={560}
      destroyOnHidden
    >
      {body}
    </Modal>
  );
}
