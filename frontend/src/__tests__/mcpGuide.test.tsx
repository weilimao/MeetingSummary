import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { McpGuideCard } from "../components/settings/McpGuideCard";
import type { McpConnectionInfo } from "../types/config";

const mockMcpInfo: McpConnectionInfo = {
  enabled: true,
  endpoint_path: "/mcp",
  http_url: "http://127.0.0.1:8765/mcp",
  auth_required: false,
  stdio_command: "E:\\Python\\python.exe",
  stdio_args: ["-m", "src.mcp_stdio"],
  project_root: "E:\\GPT\\TXHYMeetingSummary",
  tools: [
    { name: "get_meeting_summary", description: "读取完整或增量纪要" },
    { name: "generate_meeting_summary", description: "触发生成完整或增量纪要" },
  ],
  resources: [],
};

describe("McpGuideCard", () => {
  it("renders AI one-click install prompt, dynamic HTTP and Stdio guides, and copies prompt", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    const onNotifySuccess = vi.fn();
    render(<McpGuideCard mcpInfo={mockMcpInfo} onNotifySuccess={onNotifySuccess} />);

    expect(screen.getByText("MCP 服务接入与安装使用指南")).toBeInTheDocument();
    expect(screen.getByText("http://127.0.0.1:8765/mcp")).toBeInTheDocument();
    expect(screen.getByText(/请帮我将本地「AI 会议笔记（通用会议纪要助手）」的 MCP 服务安装并配置到我当前使用的 AI 客户端中/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /一键复制给 AI 帮我装 MCP/ }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(1);
    });
    const copiedPrompt = String(writeText.mock.calls[0][0]);
    expect(copiedPrompt).toContain("ai-meeting-summary");
    expect(copiedPrompt).toContain("http://127.0.0.1:8765/mcp");
    expect(copiedPrompt).toContain("E:\\Python\\python.exe");
    expect(copiedPrompt).toContain("E:\\GPT\\TXHYMeetingSummary");
    expect(copiedPrompt).toContain("get_meeting_summary");
    expect(onNotifySuccess).toHaveBeenCalledWith("复制成功：已复制 AI 一键安装提示文案");
    expect(await screen.findByText(/复制成功：已复制 AI 一键安装提示文案/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /复制成功/ })).toBeInTheDocument();

    // Switch to Stdio tab
    fireEvent.click(screen.getByText(/方式二：Stdio 命令行模式/));
    expect(await screen.findByText(/claude_desktop_config\.json/)).toBeInTheDocument();

    // Switch to Tools & Examples tab
    fireEvent.click(screen.getByText("工具说明与提问示例"));
    expect(await screen.findByText("get_meeting_summary")).toBeInTheDocument();
  });
});
