import {
  BugOutlined,
  CloudDownloadOutlined,
  FileTextOutlined,
  GithubOutlined,
  InfoCircleOutlined,
  SafetyCertificateOutlined,
  SyncOutlined,
} from "@ant-design/icons";
import { Button, Card, Descriptions, Progress, Space, Tag, Typography } from "antd";
import type { AppInfoView, UpdateViewState } from "../../types/update";
import { formatBytes, formatDateTime } from "../../utils/format";

const { Title, Paragraph, Text } = Typography;

interface AboutPanelProps {
  appInfo: AppInfoView;
  state: UpdateViewState;
  hasUpdate: boolean;
  onCheckUpdate: () => void;
  onOpenUpdateModal: () => void;
  onOpenReleaseNotes: () => void;
  onOpenExternal: (url: string) => void;
}

function describeStatus(state: UpdateViewState): { text: string; tone: "success" | "warning" | "danger" | "secondary" } {
  switch (state.phase) {
    case "checking":
      return { text: "正在检查更新…", tone: "secondary" };
    case "latest":
      return { text: `当前已是最新版本（v${state.latestVersion || state.currentVersion}）`, tone: "success" };
    case "available":
      return { text: `发现新版本 v${state.latestVersion}`, tone: "warning" };
    case "downloading":
      return { text: `正在下载 v${state.latestVersion}（${Math.floor(state.percent)}%）`, tone: "warning" };
    case "downloaded":
      return { text: `v${state.latestVersion} 已下载完成，可立即安装`, tone: "warning" };
    case "installing":
      return { text: "正在启动安装程序…", tone: "secondary" };
    case "error":
      return { text: `检查更新失败：${state.error}`, tone: "danger" };
    default:
      return { text: "尚未检查更新", tone: "secondary" };
  }
}

export function AboutPanel({
  appInfo,
  state,
  hasUpdate,
  onCheckUpdate,
  onOpenUpdateModal,
  onOpenReleaseNotes,
  onOpenExternal,
}: AboutPanelProps) {
  const version = appInfo.version || state.currentVersion;
  const status = describeStatus(state);
  const isBusy = state.phase === "checking" || state.phase === "installing";

  return (
    <div className="about-page">
      <Card className="about-hero" variant="borderless">
        <div className="about-hero-main">
          <div className="about-logo" aria-hidden>
            <InfoCircleOutlined />
          </div>
          <div>
            <Title level={3} className="about-title">
              AI 会议笔记
            </Title>
            <Space size={8} wrap>
              <Tag color="blue" aria-label="当前版本">
                {version ? `v${version}` : "版本读取中"}
              </Tag>
              <Tag>
                {appInfo.runtime === "desktop"
                  ? appInfo.platform?.toLowerCase().startsWith("darwin")
                    ? "macOS 桌面客户端"
                    : "Windows 桌面客户端"
                  : "浏览器模式"}
              </Tag>
              {appInfo.platform ? <Tag>{appInfo.platform}</Tag> : null}
            </Space>
            <Paragraph type="secondary" className="about-subtitle">
              本地离线实时转写 · 发言人区分 · AI 会议纪要与问答
            </Paragraph>
          </div>
        </div>
      </Card>

      <Card
        title={
          <span>
            <CloudDownloadOutlined /> 版本更新
          </span>
        }
        className="about-card"
      >
        <Space orientation="vertical" size={12} style={{ width: "100%" }}>
          <Text type={status.tone} className="about-status-text">
            {status.text}
          </Text>
          {state.phase === "downloading" ? (
            <Progress percent={Math.floor(state.percent)} size="small" status="active" />
          ) : null}
          {state.checkedAt ? (
            <Text type="secondary" className="about-meta">
              上次检查：{formatDateTime(state.checkedAt)}
            </Text>
          ) : null}
          <Space wrap>
            <Button type="primary" icon={<SyncOutlined spin={state.phase === "checking"} />} onClick={onCheckUpdate} disabled={isBusy}>
              检查更新
            </Button>
            {hasUpdate ? (
              <Button onClick={onOpenUpdateModal} icon={<CloudDownloadOutlined />}>
                {state.phase === "downloaded" ? "安装新版本" : state.phase === "downloading" ? "查看下载进度" : "查看新版本"}
              </Button>
            ) : null}
          </Space>
          {appInfo.runtime === "browser" ? (
            <Text type="secondary" className="about-meta">
              浏览器模式仅提供版本检查，请前往发布页下载安装包；桌面客户端支持应用内一键升级。
            </Text>
          ) : null}
        </Space>
      </Card>

      <Card
        title={
          <span>
            <FileTextOutlined /> 项目信息
          </span>
        }
        className="about-card"
      >
        <Descriptions
          column={1}
          size="small"
          items={[
            { key: "current", label: "当前版本", children: version ? `v${version}` : "—" },
            ...(state.latestVersion
              ? [
                  {
                    key: "latest",
                    label: "最新版本",
                    children: (
                      <span>
                        v{state.latestVersion}
                        {state.publishedAt ? (
                          <Text type="secondary">（发布于 {formatDateTime(state.publishedAt)}）</Text>
                        ) : null}
                      </span>
                    ),
                  },
                ]
              : []),
            ...(state.assetSize > 0
              ? [{ key: "size", label: "安装包大小", children: formatBytes(state.assetSize) }]
              : []),
          ]}
        />
        <Space wrap className="about-links">
          <Button icon={<FileTextOutlined />} onClick={onOpenReleaseNotes}>
            更新日志
          </Button>
          <Button
            icon={<GithubOutlined />}
            disabled={!appInfo.releasesUrl}
            onClick={() => onOpenExternal(appInfo.releasesUrl)}
          >
            GitHub 发布页
          </Button>
          <Button icon={<BugOutlined />} disabled={!appInfo.issuesUrl} onClick={() => onOpenExternal(appInfo.issuesUrl)}>
            问题反馈
          </Button>
        </Space>
        <Paragraph type="secondary" className="about-safety">
          <SafetyCertificateOutlined /> 升级仅替换程序文件，会议记录、声纹库、模型与配置保存在用户数据目录，升级前后保持不变。
        </Paragraph>
      </Card>
    </div>
  );
}
