import {
  ApiOutlined,
  AudioOutlined,
  FileMarkdownOutlined,
  HistoryOutlined,
  InfoCircleOutlined,
  SettingOutlined,
  SplitCellsOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Badge } from "antd";

export type NavKey =
  | "workbench"
  | "transcript"
  | "summary"
  | "quick_answer"
  | "history"
  | "settings"
  | "mcp"
  | "about";

export interface WorkbenchNavOptions {
  /** Show a red dot on the About tab when a newer release is available. */
  aboutBadge?: boolean;
}

function buildAboutItem(aboutBadge: boolean) {
  return {
    key: "about",
    label: (
      <span>
        <Badge dot={aboutBadge} offset={[4, -2]}>
          <span>
            <InfoCircleOutlined /> 关于
          </span>
        </Badge>
      </span>
    ),
  };
}

export function buildWorkbenchNavItems(isDesktopSplit: boolean, options: WorkbenchNavOptions = {}) {
  const aboutItem = buildAboutItem(Boolean(options.aboutBadge));
  if (isDesktopSplit) {
    return [
      {
        key: "workbench",
        label: (
          <span>
            <SplitCellsOutlined /> 实时工作台（逐字稿 &amp; AI 纪要）
          </span>
        ),
      },
      {
        key: "quick_answer",
        label: (
          <span>
            <ThunderboltOutlined /> AI 快速回答
          </span>
        ),
      },
      {
        key: "history",
        label: (
          <span>
            <HistoryOutlined /> 历史记录
          </span>
        ),
      },
      {
        key: "settings",
        label: (
          <span>
            <SettingOutlined /> API &amp; 声纹库
          </span>
        ),
      },
      {
        key: "mcp",
        label: (
          <span>
            <ApiOutlined /> MCP 使用指南
          </span>
        ),
      },
      aboutItem,
    ];
  }

  return [
    {
      key: "transcript",
      label: (
        <span>
          <AudioOutlined /> 逐字稿
        </span>
      ),
    },
    {
      key: "summary",
      label: (
        <span>
          <FileMarkdownOutlined /> AI 纪要
        </span>
      ),
    },
    {
      key: "quick_answer",
      label: (
        <span>
          <ThunderboltOutlined /> 快速回答
        </span>
      ),
    },
    {
      key: "history",
      label: (
        <span>
          <HistoryOutlined /> 历史
        </span>
      ),
    },
    {
      key: "settings",
      label: (
        <span>
          <SettingOutlined /> 设置
        </span>
      ),
    },
    {
      key: "mcp",
      label: (
        <span>
          <ApiOutlined /> MCP
        </span>
      ),
    },
    aboutItem,
  ];
}
