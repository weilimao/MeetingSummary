import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

const mockConfig = {
  runtime_mode: "light_cpu",
  capabilities: {
    sherpa_onnx_installed: true,
    funasr_installed: false,
    torch_installed: false,
    cuda_available: false,
    gpu_name: null,
    gpu_large_ready: false,
  },
  models: { asr_ready: true, speaker_ready: true, vad_ready: true },
  asr: {
    provider: "sherpa_onnx",
    device: "cpu",
    language: "zh_en",
    language_presets: [
      { code: "zh_en", label: "中英混搭（推荐）", mode: "mixed" },
      { code: "zh", label: "纯中文（普通话）", mode: "single" },
    ],
    enable_speech_gate: true,
    silero_vad_threshold: 0.5,
    sherpa_num_threads: 1,
    funasr_model: "",
    hotwords: "",
    openai_base_url: "",
    openai_model: "",
    has_openai_api_key: false,
  },
  llm: {
    active_profile: "openai_default",
    summary_interval_seconds: 60,
    summary_detail_level: "detailed",
    detail_level_presets: [
      { code: "compact", label: "篇幅：精简概览" },
      { code: "detailed", label: "篇幅：详尽细节（推荐）" },
    ],
    profiles: {
      openai_default: {
        provider: "openai",
        base_url: "https://api.openai.com/v1",
        model: "gpt-4o-mini",
        temperature: 0.2,
        max_tokens: 4096,
        has_api_key: true,
        api_key_masked: "sk-1...abcd",
      },
    },
  },
  speaker: {
    enabled: true,
    local_multi_speaker: true,
    cluster_match_threshold: 0.54,
    enable_speaker_split: true,
    sherpa_num_threads: 1,
    max_embedding_duration_ms: 3500,
    local_user_name: "我",
    local_user_role: "",
    registry_match_threshold: 0.65,
  },
  audio: {
    enable_mic: true,
    enable_loopback: true,
  },
};

describe("App fullscreen responsive workbench", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mockConfig.audio.enable_mic = true;
    mockConfig.audio.enable_loopback = true;
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1440 });
    vi.stubGlobal(
      "WebSocket",
      class {
        onmessage = null;
        onclose = null;
        close() {}
      },
    );
    const meetings = [
      {
        meeting_id: "mtg_hist_1",
        title: "产品需求评审",
        status: "ended",
        is_actually_running: false,
        started_at: "2026-12-08T10:00:00Z",
        ended_at: "2026-12-08T10:30:00Z",
        turn_count: 12,
        incremental_summary_count: 1,
        final_summary_count: 1,
        has_incremental_summary: true,
        has_final_summary: true,
      },
      {
        meeting_id: "mtg_hist_2",
        title: "轨交系统同步",
        status: "ended",
        is_actually_running: false,
        started_at: "2026-12-08T14:00:00Z",
        ended_at: "2026-12-08T14:30:00Z",
        turn_count: 20,
        incremental_summary_count: 2,
        final_summary_count: 0,
        has_incremental_summary: true,
        has_final_summary: false,
      },
    ];
    fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/llm/openai_default/key")) {
        return new Response(
          JSON.stringify({ profile_name: "openai_default", api_key: "sk-12345678abcd" }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config/audio") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        if (typeof body.enable_mic === "boolean") mockConfig.audio.enable_mic = body.enable_mic;
        if (typeof body.enable_loopback === "boolean") {
          mockConfig.audio.enable_loopback = body.enable_loopback;
        }
        return new Response(
          JSON.stringify({
            ok: true,
            enable_mic: mockConfig.audio.enable_mic,
            enable_loopback: mockConfig.audio.enable_loopback,
            audio_devices: {},
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/start") && method === "POST") {
        return new Response(
          JSON.stringify({
            meeting: {
              meeting_id: "mtg_live_1",
              title: "轨交2",
              status: "running",
              started_at: "2026-12-08T17:00:00Z",
            },
            audio_devices: {},
            audio_channels: { enable_mic: true, enable_loopback: true },
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/stop") && method === "POST") {
        meetings.unshift({
          meeting_id: "mtg_live_1",
          title: "轨交2",
          status: "ended",
          is_actually_running: false,
          started_at: "2026-12-08T17:00:00Z",
          ended_at: "2026-12-08T17:10:00Z",
          turn_count: 5,
          incremental_summary_count: 1,
          final_summary_count: 0,
          has_incremental_summary: true,
          has_final_summary: false,
        });
        return new Response(
          JSON.stringify({
            meeting: meetings[0],
            saved: true,
            turn_count: 5,
            incremental_summary_count: 1,
            final_summary_count: 0,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/mtg_live_1/title") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        const target = meetings.find((m) => m.meeting_id === "mtg_live_1");
        if (target) target.title = body.title;
        return new Response(JSON.stringify({ meeting: target }), { status: 200 });
      }
      if (url.includes("/api/meetings/mtg_live_1") && method === "GET") {
        return new Response(
          JSON.stringify({
            meeting: meetings[0],
            is_actually_running: false,
            turns: [],
            summaries: [],
            latest_final_summary: null,
            latest_incremental_summary: null,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/merged/preview") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        const m1Kind = body.source_overrides?.mtg_hist_1 || "final";
        return new Response(
          JSON.stringify({
            merged_markdown: "# 合并纪要\n## 会议 1\n内容",
            sources: [
              {
                meeting_id: "mtg_hist_1",
                title: "产品需求评审",
                started_at: "2026-12-08T10:00:00Z",
                summary_kind: m1Kind,
                summary_label: m1Kind === "incremental" ? "实时增量纪要" : "完整会议纪要",
                available_kinds: ["final", "incremental"],
                char_count: 100,
              },
              {
                meeting_id: "mtg_hist_2",
                title: "轨交系统同步",
                started_at: "2026-12-08T14:00:00Z",
                summary_kind: "incremental",
                summary_label: "实时增量纪要",
                available_kinds: ["incremental"],
                char_count: 120,
              },
            ],
            skipped: [],
            truncated: false,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/merged/qa/stream") && method === "POST") {
        const sse = 'data: {"delta":"合并查询结果：均已确认。"}\n\ndata: {"done":true}\n\n';
        return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
      }
      if (url.includes("/api/qa/voice/start") && method === "POST") {
        return new Response(JSON.stringify({ recording: true, channel: "remote_loopback", mode: "standalone_stream" }), { status: 200 });
      }
      if (url.includes("/api/qa/voice/stop") && method === "POST") {
        return new Response(JSON.stringify({ text: "远程提问测试问题", channel: "remote_loopback", duration_ms: 1200 }), { status: 200 });
      }
      if (url.includes("/api/meetings/import") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        const imported = (body.files || []).map((f: { filename: string }, idx: number) => ({
          meeting_id: `mtg_imp_${idx + 1}`,
          title: f.filename.replace(/\.md$/i, ""),
          turn_count: 3,
          has_final_summary: true,
          has_incremental_summary: false,
        }));
        for (const item of imported) {
          meetings.unshift({
            meeting_id: item.meeting_id,
            title: item.title,
            status: "ended",
            is_actually_running: false,
            started_at: "2026-12-08T18:00:00Z",
            ended_at: "2026-12-08T18:10:00Z",
            turn_count: item.turn_count,
            incremental_summary_count: 0,
            final_summary_count: 1,
            has_incremental_summary: false,
            has_final_summary: true,
          });
        }
        return new Response(JSON.stringify({ ok: true, imported, errors: [] }), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings/mtg_hist_1/title") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        meetings[0].title = body.title;
        return new Response(JSON.stringify({ meeting: meetings[0] }), { status: 200 });
      }
      if (url.includes("/api/meetings/mtg_hist_1") && method === "DELETE") {
        meetings.length = 0;
        return new Response(
          JSON.stringify({ ok: true, meeting_id: "mtg_hist_1", deleted_archives: 1 }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/mtg_hist_1") && method === "GET") {
        return new Response(
          JSON.stringify({
            meeting: meetings[0],
            is_actually_running: false,
            turns: [
              {
                turn_id: "turn_hist_1",
                meeting_id: "mtg_hist_1",
                channel: "remote_loopback",
                speaker_id: "spk_1",
                speaker_name: "发言人 1",
                speaker_role: "",
                text: "确认本周五正式上线。",
                start_ms: 1000,
                end_ms: 3000,
              },
            ],
            summaries: [
              {
                meeting_id: "mtg_hist_1",
                is_incremental: false,
                content_markdown: "## 结论\n- 已确定本周五发布。",
                model_used: "gpt-4o-mini",
                turn_count_covered: 1,
                created_at: "2026-12-08T10:30:00Z",
              },
            ],
            latest_final_summary: {
              meeting_id: "mtg_hist_1",
              is_incremental: false,
              content_markdown: "## 结论\n- 已确定本周五发布。",
              model_used: "gpt-4o-mini",
              turn_count_covered: 1,
              created_at: "2026-12-08T10:30:00Z",
            },
            latest_incremental_summary: null,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings }), { status: 200 });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("renders fullscreen split workbench on desktop and switches to settings with Ant Design Select", async () => {
    const { container } = render(<App />);

    await waitFor(() => {
      expect(screen.getByText("AI 会议笔记")).toBeInTheDocument();
    });
    expect(screen.getByText("分角色逐字稿")).toBeInTheDocument();
    expect(screen.getByText("生成完整纪要")).toBeInTheDocument();
    expect(container.querySelectorAll("select").length).toBe(0);

    fireEvent.click(screen.getByText("API & 声纹库"));
    await waitFor(() => {
      expect(screen.getByText("AI 总结接口配置（OpenAI / Anthropic）")).toBeInTheDocument();
    });
    expect(screen.queryByText("MCP 服务接入与安装使用指南")).not.toBeInTheDocument();
    expect(container.querySelectorAll("select").length).toBe(0);
    expect(container.querySelectorAll(".ant-select").length).toBeGreaterThanOrEqual(4);
    expect(screen.getByPlaceholderText("姓名（如：张三）")).toBeInTheDocument();

    const apiKeyInput = screen.getByPlaceholderText("已配置 (sk-1...abcd)") as HTMLInputElement;
    expect(apiKeyInput.type).toBe("password");
    expect(apiKeyInput.value).toBe("");

    const eyeIcon = container.querySelector(".ant-input-password-icon") as HTMLElement;
    expect(eyeIcon).not.toBeNull();
    fireEvent.click(eyeIcon);

    await waitFor(() => {
      expect(apiKeyInput.type).toBe("text");
      expect(apiKeyInput.value).toBe("sk-12345678abcd");
    });

    fireEvent.click(eyeIcon);
    await waitFor(() => {
      expect(apiKeyInput.type).toBe("password");
    });

    // Switch to independent top-level MCP tab & verify copy toast
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    fireEvent.click(screen.getByText("MCP 使用指南"));
    expect(await screen.findByText("MCP 服务接入与安装使用指南")).toBeInTheDocument();
    const copyAiBtn = screen.getByRole("button", { name: /一键复制给 AI 帮我装 MCP/ });
    fireEvent.click(copyAiBtn);
    expect((await screen.findAllByText(/复制成功：已复制 AI 一键安装提示文案/)).length).toBeGreaterThanOrEqual(1);
  }, 15000);

  it("supports renaming and deleting history meetings", async () => {
    render(<App />);

    fireEvent.click(await screen.findByText("历史记录"));
    expect(await screen.findByText("产品需求评审")).toBeInTheDocument();

    // Rename flow
    fireEvent.click(screen.getByLabelText("编辑名称 产品需求评审"));
    const titleInput = await screen.findByPlaceholderText("请输入新的会议名称");
    fireEvent.change(titleInput, { target: { value: "产品需求评审-终版" } });
    fireEvent.click(await screen.findByText(/^保\s*存$/));

    await waitFor(() => {
      expect(screen.getByText("产品需求评审-终版")).toBeInTheDocument();
    });

    // Delete flow with Popconfirm
    fireEvent.click(screen.getByLabelText("删除 产品需求评审-终版"));
    fireEvent.click(await screen.findByText("确认删除"));

    await waitFor(() => {
      expect(screen.queryByText("产品需求评审-终版")).not.toBeInTheDocument();
    });
  }, 15000);

  it("supports saved-banner rename, multi-select merged Q&A, and voice question recognition", async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("AI 会议笔记")).toBeInTheDocument();
    });

    // 1. Start and stop listening -> saved banner displays "编辑名称" and renames in place
    fireEvent.click(screen.getByText("开始监听"));
    fireEvent.click(await screen.findByText("停止监听"));

    expect(await screen.findByText(/已保存「轨交2」/)).toBeInTheDocument();
    fireEvent.click(screen.getByText("编辑名称"));
    const renameInput = await screen.findByPlaceholderText("请输入新的会议名称");
    fireEvent.change(renameInput, { target: { value: "轨交2-终版" } });
    fireEvent.click(await screen.findByText(/^保\s*存$/));

    expect(await screen.findByText(/已保存「轨交2-终版」/)).toBeInTheDocument();

    // 2. Multi-select history summaries and click "合并纪要并提问"
    fireEvent.click(screen.getAllByText("历史记录")[0]);
    const cb1 = await screen.findByLabelText("选择合并 产品需求评审");
    const cb2 = await screen.findByLabelText("选择合并 轨交系统同步");
    fireEvent.click(cb1);
    fireEvent.click(cb2);
    fireEvent.click(screen.getByText("合并纪要并提问"));

    expect(await screen.findByText(/跨会议联合问答：已合并 2 场内容/)).toBeInTheDocument();
    expect(screen.getByLabelText("切换 产品需求评审 纪要来源")).toBeInTheDocument();

    // 3. Voice question recording -> stop -> auto-recognize & auto-send to merged Q&A
    fireEvent.click(screen.getByText("听远程提问"));
    fireEvent.click(await screen.findByText(/停止并提问/));

    expect(await screen.findByText("远程提问测试问题")).toBeInTheDocument();
    expect(await screen.findByText("合并查询结果：均已确认。")).toBeInTheDocument();
    const qaInput = screen.getByPlaceholderText("针对已合并的多场会议纪要提问...") as HTMLInputElement;
    expect(qaInput.value).toBe("");
  }, 30000);

  it("renders default-on local mic and remote audio switches and persists toggles", async () => {
    mockConfig.audio.enable_mic = true;
    mockConfig.audio.enable_loopback = true;
    render(<App />);

    const micSwitch = await screen.findByRole("switch", { name: "本地麦克风监听开关" });
    const remoteSwitch = await screen.findByRole("switch", { name: "远端声音监听开关" });
    expect(micSwitch).toHaveAttribute("aria-checked", "true");
    expect(remoteSwitch).toHaveAttribute("aria-checked", "true");

    fireEvent.click(micSwitch);
    await waitFor(() => {
      expect(micSwitch).toHaveAttribute("aria-checked", "false");
    });

    fireEvent.click(remoteSwitch);
    await waitFor(() => {
      expect(remoteSwitch).toHaveAttribute("aria-checked", "false");
    });

    const audioCalls = fetchMock.mock.calls.filter(([u]) => String(u).includes("/api/config/audio"));
    expect(audioCalls.length).toBe(2);
  }, 15000);

  it("imports exported meeting markdown files in HistoryPanel and lists them", async () => {
    render(<App />);

    fireEvent.click(await screen.findByText("历史记录"));
    const fileInput = await screen.findByLabelText("选择导入会议文件");
    const file = new File(["# 分享测试会议\n\n## 分角色逐字稿\n- [00:00:01][张三]: 你好"], "分享测试会议.md", {
      type: "text/markdown",
    });
    fireEvent.change(fileInput, { target: { files: [file] } });

    expect(await screen.findByText("分享测试会议")).toBeInTheDocument();
  }, 15000);

  it("collapses and expands merged Q&A banner and answer box without losing state", async () => {
    render(<App />);

    fireEvent.click(await screen.findByText("历史记录"));
    fireEvent.click(await screen.findByLabelText("选择合并 产品需求评审"));
    fireEvent.click(await screen.findByLabelText("选择合并 轨交系统同步"));
    fireEvent.click(screen.getByText("合并纪要并提问"));

    expect(await screen.findByText(/跨会议联合问答：已合并 2 场内容/)).toBeInTheDocument();
    expect(screen.getByLabelText("切换 产品需求评审 纪要来源")).toBeInTheDocument();

    const qaInput = screen.getByPlaceholderText("针对已合并的多场会议纪要提问...") as HTMLInputElement;
    fireEvent.change(qaInput, { target: { value: "核心结论有哪些？" } });
    fireEvent.click(screen.getByText("提问"));

    expect(await screen.findByText("核心结论有哪些？")).toBeInTheDocument();
    expect(await screen.findByText("合并查询结果：均已确认。")).toBeInTheDocument();

    // Collapse the entire merged banner + answer box
    fireEvent.click(screen.getByText("收起"));

    await waitFor(() => {
      expect(screen.queryByLabelText("切换 产品需求评审 纪要来源")).not.toBeInTheDocument();
      expect(screen.queryByText("合并查询结果：均已确认。")).not.toBeInTheDocument();
    });
    expect(screen.getByText(/跨会议联合问答：已合并 2 场内容 · 提问：核心结论有哪些？/)).toBeInTheDocument();
    expect(screen.getByPlaceholderText("针对已合并的多场会议纪要提问...")).toBeInTheDocument();

    // Expand back and verify preserved state
    fireEvent.click(screen.getByText("展开"));

    expect(await screen.findByLabelText("切换 产品需求评审 纪要来源")).toBeInTheDocument();
    expect(screen.getByText("核心结论有哪些？")).toBeInTheDocument();
    expect(screen.getByText("合并查询结果：均已确认。")).toBeInTheDocument();

    // Sending a new question while collapsed auto-expands
    fireEvent.click(screen.getByText("收起"));
    await waitFor(() => {
      expect(screen.queryByText("合并查询结果：均已确认。")).not.toBeInTheDocument();
    });

    fireEvent.change(screen.getByPlaceholderText("针对已合并的多场会议纪要提问..."), {
      target: { value: "交付节点是什么？" },
    });
    fireEvent.click(screen.getByText("提问"));

    expect(await screen.findByText("交付节点是什么？")).toBeInTheDocument();
    expect(await screen.findByLabelText("切换 产品需求评审 纪要来源")).toBeInTheDocument();
    expect(await screen.findByText("合并查询结果：均已确认。")).toBeInTheDocument();

    // Exit merged mode -> single answer box still has its own collapse button
    fireEvent.click(screen.getByText("退出"));
    await waitFor(() => {
      expect(screen.queryByText(/跨会议联合问答：已合并 2 场内容/)).not.toBeInTheDocument();
    });
    fireEvent.click(screen.getByText("收起"));
    await waitFor(() => {
      expect(screen.queryByText("合并查询结果：均已确认。")).not.toBeInTheDocument();
    });
    expect(screen.getByText("提问：交付节点是什么？")).toBeInTheDocument();
    fireEvent.click(screen.getByText("展开"));
    expect(await screen.findByText("合并查询结果：均已确认。")).toBeInTheDocument();
  }, 30000);

  it("exits viewed historical meeting from TopControlBar and HistoryPanel without clearing merged Q&A", async () => {
    render(<App />);

    // Open historical meeting detail from HistoryPanel
    fireEvent.click(await screen.findByText("历史记录"));
    const detailButtons = await screen.findAllByText("总结详情");
    fireEvent.click(detailButtons[0]);

    expect(await screen.findByText("确认本周五正式上线。")).toBeInTheDocument();
    expect(await screen.findByText("已确定本周五发布。")).toBeInTheDocument();
    expect((screen.getByPlaceholderText("输入会议主题...") as HTMLInputElement).value).toBe("产品需求评审");

    // Exit from TopControlBar
    const exitTopBtn = await screen.findByRole("button", { name: /退出查看/ });
    fireEvent.click(exitTopBtn);

    await waitFor(() => {
      expect(screen.queryByText("确认本周五正式上线。")).not.toBeInTheDocument();
      expect(screen.queryByText("已确定本周五发布。")).not.toBeInTheDocument();
      expect(screen.queryByRole("button", { name: /退出查看/ })).not.toBeInTheDocument();
    });
    expect((screen.getByPlaceholderText("输入会议主题...") as HTMLInputElement).value).toMatch(
      /^会议 \d{4}-\d{2}-\d{2} \d{2}:\d{2}$/,
    );
    expect(screen.getByRole("button", { name: /预览全文/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /导出 MD/ })).toBeDisabled();

    // Open again, go back to HistoryPanel, and exit from active card
    fireEvent.click(screen.getByText("历史记录"));
    const transcriptButtons = await screen.findAllByText("逐字稿");
    fireEvent.click(transcriptButtons[0]);
    expect(await screen.findByText("确认本周五正式上线。")).toBeInTheDocument();

    fireEvent.click(screen.getByText("历史记录"));
    const exitBtnsInHistory = await screen.findAllByRole("button", { name: /退出查看/ });
    expect(exitBtnsInHistory.length).toBeGreaterThanOrEqual(2);
    fireEvent.click(exitBtnsInHistory[exitBtnsInHistory.length - 1]);

    await waitFor(() => {
      expect(screen.queryByRole("button", { name: /退出查看/ })).not.toBeInTheDocument();
    });
    expect((screen.getByPlaceholderText("输入会议主题...") as HTMLInputElement).value).toMatch(
      /^会议 \d{4}-\d{2}-\d{2} \d{2}:\d{2}$/,
    );

    // Verify merged Q&A context is preserved when exiting single viewed meeting
    fireEvent.click(await screen.findByLabelText("选择合并 产品需求评审"));
    fireEvent.click(await screen.findByLabelText("选择合并 轨交系统同步"));
    fireEvent.click(screen.getByText("合并纪要并提问"));
    expect(await screen.findByText(/跨会议联合问答：已合并 2 场内容/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("历史记录"));
    fireEvent.click((await screen.findAllByText("总结详情"))[0]);
    expect(await screen.findByText("确认本周五正式上线。")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: /退出查看/ }));

    await waitFor(() => {
      expect(screen.queryByText("确认本周五正式上线。")).not.toBeInTheDocument();
    });
    expect(screen.getByText(/跨会议联合问答：已合并 2 场内容/)).toBeInTheDocument();

    // While listening is active, exit-view button must not appear
    fireEvent.click(screen.getByRole("button", { name: /开始监听/ }));
    expect(await screen.findByRole("button", { name: /停止监听/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /退出查看/ })).not.toBeInTheDocument();
  }, 45000);
});
