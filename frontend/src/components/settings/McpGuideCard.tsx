import {
  ApiOutlined,
  CheckCircleOutlined,
  CheckOutlined,
  CodeOutlined,
  CopyOutlined,
  RobotOutlined,
} from "@ant-design/icons";
import { Alert, Button, Card, Space, Tabs, Tag, Typography } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import type { McpConnectionInfo } from "../../types/config";
import { copyText } from "../../utils/clipboard";

interface McpGuideCardProps {
  mcpInfo: McpConnectionInfo | null;
  onNotifySuccess?: (msg: string) => void;
  onNotifyError?: (msg: string) => void;
}

const DEFAULT_TOOLS = [
  {
    name: "get_meeting_summary",
    description:
      "获取指定或最近一场会议的完整纪要（final）、实时增量纪要（incremental）、自动降级（auto）或两者同时返回（both）。",
  },
  {
    name: "generate_meeting_summary",
    description: "主动生成或刷新指定会议的实时增量纪要或完整会议纪要。",
  },
  {
    name: "list_meetings",
    description: "列出本地记录的会议会话，返回每场会议是否具备完整纪要或增量纪要。",
  },
  {
    name: "get_meeting_transcript",
    description: "读取分角色逐字稿原文，支持按发言人过滤与分页。",
  },
  {
    name: "get_merged_summaries",
    description: "按指定顺序合并多场会议的完整纪要或增量纪要。",
  },
];

export function McpGuideCard({
  mcpInfo,
  onNotifySuccess,
  onNotifyError,
}: McpGuideCardProps) {
  const [copyFeedback, setCopyFeedback] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const enabled = mcpInfo?.enabled ?? true;
  const httpUrl =
    mcpInfo?.http_url ||
    (typeof window !== "undefined" ? `${window.location.origin}/mcp` : "http://127.0.0.1:8765/mcp");
  const stdioCommand = mcpInfo?.stdio_command || "python";
  const stdioArgs = mcpInfo?.stdio_args?.length ? mcpInfo.stdio_args : ["-m", "src.mcp_stdio"];
  const projectRoot = mcpInfo?.project_root || ".";
  const tools = mcpInfo?.tools?.length ? mcpInfo.tools : DEFAULT_TOOLS;

  const httpConfigJson = useMemo(() => {
    const serverEntry: Record<string, unknown> = {
      url: httpUrl,
    };
    if (mcpInfo?.auth_required) {
      serverEntry.headers = {
        Authorization: "Bearer <你的 MCP_AUTH_TOKEN>",
      };
    }
    return JSON.stringify(
      {
        mcpServers: {
          "ai-meeting-summary": serverEntry,
        },
      },
      null,
      2,
    );
  }, [httpUrl, mcpInfo?.auth_required]);

  const stdioConfigJson = useMemo(() => {
    return JSON.stringify(
      {
        mcpServers: {
          "ai-meeting-summary": {
            command: stdioCommand,
            args: stdioArgs,
            cwd: projectRoot,
          },
        },
      },
      null,
      2,
    );
  }, [stdioCommand, stdioArgs, projectRoot]);

  const aiInstallPrompt = useMemo(() => {
    const authHint = mcpInfo?.auth_required
      ? "\n   - 注意：本服务开启了 Token 校验，请在请求头中附带 Authorization: Bearer <你的 MCP_AUTH_TOKEN>"
      : "";
    return [
      "请帮我将本地「AI 会议笔记（通用会议纪要助手）」的 MCP 服务安装并配置到我当前使用的 AI 客户端中：",
      "",
      "1. 服务名称：ai-meeting-summary",
      "2. 接入方式（按当前客户端能力二选一，优先选方式一）：",
      `   - 方式一（Streamable HTTP，推荐，实时共享会中状态）：`,
      `     接入 URL：${httpUrl}`,
      `     （注意：若客户端配置文件要求字段名为 "serverUrl" 而非 "url"，请使用 "serverUrl": "${httpUrl}"）${authHint}`,
      `   - 方式二（Stdio 本地进程，关闭桌面软件后也可查历史纪要）：`,
      `     command：${stdioCommand}`,
      `     args：${JSON.stringify(stdioArgs)}`,
      `     cwd：${projectRoot}`,
      "",
      "3. 配置完成后请帮我刷新/重载 MCP 服务连接，并调用 list_meetings 或 get_meeting_summary（支持 summary_type: final 完整纪要 / incremental 实时增量纪要 / auto / both）验证能否正常读取我的会议纪要。",
    ].join("\n");
  }, [httpUrl, mcpInfo?.auth_required, projectRoot, stdioArgs, stdioCommand]);

  const handleCopy = async (key: string, text: string, label: string) => {
    const ok = await copyText(text);
    if (ok) {
      const msg = `复制成功：已复制${label}`;
      setCopyFeedback(msg);
      setCopiedKey(key);
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = window.setTimeout(() => {
        setCopiedKey((prev) => (prev === key ? null : prev));
      }, 2000);
      onNotifySuccess?.(msg);
    } else {
      const msg = `复制${label}失败，请手动选中复制`;
      setCopyFeedback(msg);
      onNotifyError?.(msg);
    }
  };

  return (
    <Card
      title={
        <Space size={8} wrap>
          <ApiOutlined />
          <span>MCP 服务接入与安装使用指南</span>
          <Tag color={enabled ? "success" : "default"} icon={enabled ? <CheckCircleOutlined /> : undefined}>
            {enabled ? "已就绪 · Streamable HTTP + Stdio" : "已禁用"}
          </Tag>
        </Space>
      }
      style={{ gridColumn: "1 / -1" }}
    >
      <Space orientation="vertical" size={12} style={{ width: "100%" }}>
        <div className="mcp-ai-prompt-box">
          <div className="mcp-ai-prompt-header">
            <Space size={8} wrap>
              <RobotOutlined style={{ color: "var(--brand-primary)" }} />
              <strong>懒人一键装：复制文案发给 AI 助手，让 AI 自动帮你装好 MCP</strong>
              <Tag color="processing">推荐</Tag>
            </Space>
            <Button
              type="primary"
              size="small"
              icon={copiedKey === "ai_prompt" ? <CheckOutlined /> : <CopyOutlined />}
              onClick={() => handleCopy("ai_prompt", aiInstallPrompt, " AI 一键安装提示文案")}
            >
              {copiedKey === "ai_prompt" ? "复制成功" : "一键复制给 AI 帮我装 MCP"}
            </Button>
          </div>
          <pre className="mcp-code-block mcp-ai-prompt-pre">{aiInstallPrompt}</pre>
        </div>

        <Alert
          type="info"
          showIcon
          title="外部 AI 客户端（Antigravity、Cursor、Claude Desktop、Cherry Studio、Cline 等）可通过 MCP 直接读取或触发生成「完整会议纪要」与「实时增量纪要」"
          description={
            <span>
              推荐优先使用 <strong>HTTP 模式</strong>（与当前桌面服务共享实时会议状态）；若希望关闭软件后仍可查询历史纪要，可配置{" "}
              <strong>Stdio 命令行模式</strong>。
            </span>
          }
        />

        <div className="mcp-endpoint-bar">
          <div className="mcp-endpoint-item">
            <span className="field-label">HTTP 接入地址 (Streamable HTTP)</span>
            <Space size={8} wrap>
              <Typography.Text code className="mcp-inline-code">
                {httpUrl}
              </Typography.Text>
              <Button
                size="small"
                icon={copiedKey === "http_url" ? <CheckOutlined /> : <CopyOutlined />}
                onClick={() => handleCopy("http_url", httpUrl, " HTTP 接入地址")}
              >
                {copiedKey === "http_url" ? "复制成功" : "复制地址"}
              </Button>
            </Space>
          </div>
          <div className="mcp-endpoint-item">
            <span className="field-label">Stdio 启动命令</span>
            <Space size={8} wrap>
              <Typography.Text code className="mcp-inline-code">
                {`${stdioCommand} ${stdioArgs.join(" ")}`}
              </Typography.Text>
              <Button
                size="small"
                icon={copiedKey === "stdio_cmd" ? <CheckOutlined /> : <CodeOutlined />}
                onClick={() =>
                  handleCopy("stdio_cmd", `${stdioCommand} ${stdioArgs.join(" ")}`, " Stdio 启动命令")
                }
              >
                {copiedKey === "stdio_cmd" ? "复制成功" : "复制命令"}
              </Button>
            </Space>
          </div>
        </div>

        {copyFeedback && (
          <Typography.Text type="success" style={{ fontSize: 12 }}>
            {copyFeedback}
          </Typography.Text>
        )}

        <Tabs
          defaultActiveKey="http"
          size="small"
          items={[
            {
              key: "http",
              label: "方式一：HTTP 模式（推荐）",
              children: (
                <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    1. 启动本软件（保持服务运行） → 2. 复制下方配置到客户端的 MCP 配置文件（如 Antigravity{" "}
                    <code>mcp_config.json</code>、Cursor <code>.cursor/mcp.json</code>、Cherry Studio 等） → 3. 刷新客户端 MCP 工具列表即可使用。
                  </Typography.Text>
                  <div className="mcp-code-wrap">
                    <div className="mcp-code-header">
                      <span>MCP 客户端 JSON 配置（Streamable HTTP）</span>
                      <Button
                        size="small"
                        type="primary"
                        ghost
                        icon={copiedKey === "http_json" ? <CheckOutlined /> : <CopyOutlined />}
                        onClick={() => handleCopy("http_json", httpConfigJson, " HTTP MCP 配置")}
                      >
                        {copiedKey === "http_json" ? "复制成功" : "复制配置 JSON"}
                      </Button>
                    </div>
                    <pre className="mcp-code-block">{httpConfigJson}</pre>
                  </div>
                  <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                    提示：部分客户端将 HTTP 字段命名为 <code>serverUrl</code>（如部分版本 Antigravity / Windsurf），若提示缺少 url/serverUrl，请将上方{" "}
                    <code>&quot;url&quot;</code> 改为 <code>&quot;serverUrl&quot;</code>。
                  </Typography.Text>
                </Space>
              ),
            },
            {
              key: "stdio",
              label: "方式二：Stdio 命令行模式（离线可用）",
              children: (
                <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    1. 无需启动本软件界面（直连 SQLite WAL 数据库，即使开会监听中也能并发安全读取） → 2. 将下方含本机真实 Python 路径与项目目录的 JSON 写入{" "}
                    <code>claude_desktop_config.json</code> 或客户端 MCP 配置 → 3. 重启客户端生效。
                  </Typography.Text>
                  <div className="mcp-code-wrap">
                    <div className="mcp-code-header">
                      <span>MCP 客户端 JSON 配置（Stdio 本地进程）</span>
                      <Button
                        size="small"
                        type="primary"
                        ghost
                        icon={copiedKey === "stdio_json" ? <CheckOutlined /> : <CopyOutlined />}
                        onClick={() => handleCopy("stdio_json", stdioConfigJson, " Stdio MCP 配置")}
                      >
                        {copiedKey === "stdio_json" ? "复制成功" : "复制配置 JSON"}
                      </Button>
                    </div>
                    <pre className="mcp-code-block">{stdioConfigJson}</pre>
                  </div>
                </Space>
              ),
            },
            {
              key: "tools",
              label: "工具说明与提问示例",
              children: (
                <Space orientation="vertical" size={10} style={{ width: "100%" }}>
                  <div className="mcp-tools-list">
                    {tools.map((tool) => (
                      <div key={tool.name} className="mcp-tool-row">
                        <Typography.Text code>{tool.name}</Typography.Text>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          {tool.description}
                        </Typography.Text>
                      </div>
                    ))}
                  </div>
                  <div className="mcp-code-wrap">
                    <div className="mcp-code-header">
                      <span>对话提问示例（直接向你的 AI 助手发送）</span>
                    </div>
                    <div className="mcp-examples-list">
                      <div>• 「调用会议纪要 MCP，获取最近一场会议的完整纪要（summary_type=final），整理出我的待办清单。」</div>
                      <div>• 「帮我拉取当前正在进行会议的最新实时增量纪要（summary_type=incremental），看看刚才讨论了什么。」</div>
                      <div>• 「列出最近的会议记录，对比其中两场关于接口改造的纪要差异。」</div>
                    </div>
                  </div>
                </Space>
              ),
            },
          ]}
        />
      </Space>
    </Card>
  );
}
