import {
  AudioOutlined,
  FileMarkdownOutlined,
  HistoryOutlined,
  SettingOutlined,
  SplitCellsOutlined,
} from "@ant-design/icons";

export type NavKey = "workbench" | "transcript" | "summary" | "history" | "settings";

export function buildWorkbenchNavItems(isDesktopSplit: boolean) {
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
  ];
}
