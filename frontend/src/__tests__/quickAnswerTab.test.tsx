import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
    language_presets: [{ code: "zh_en", label: "中英混搭（推荐）", mode: "mixed" }],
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
    enable_incremental_summary: true,
    summary_interval_seconds: 60,
    summary_detail_level: "detailed",
    detail_level_presets: [{ code: "detailed", label: "篇幅：详尽细节（推荐）" }],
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
  audio: { enable_mic: true, enable_loopback: true },
  quick_answer: { role_name: "", role_prompt: "" },
};

describe("AI Quick Answer standalone tab", () => {
  let sockets: Array<{ onmessage: ((ev: { data: string }) => void) | null; onclose: (() => void) | null }>;
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    sockets = [];
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1440 });
    vi.stubGlobal(
      "WebSocket",
      class {
        onmessage: ((ev: { data: string }) => void) | null = null;
        onclose: (() => void) | null = null;
        constructor() {
          sockets.push(this);
        }
        close() {}
      },
    );

    fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/mcp")) {
        return new Response(JSON.stringify({ enabled: true, http_url: "http://127.0.0.1:8765/mcp" }), {
          status: 200,
        });
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings: [] }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/status")) {
        return new Response(JSON.stringify({ listening: false, mode: null }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/start") && method === "POST") {
        return new Response(JSON.stringify({ listening: true, mode: "standalone_stream" }), {
          status: 200,
        });
      }
      if (url.includes("/api/quick-answer/stop") && method === "POST") {
        return new Response(JSON.stringify({ listening: false, mode: null }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/stream") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        const sseBody =
          `data: ${JSON.stringify({ delta: "> **译文**：接口联调时间定在周几？\n\n" })}\n\n` +
          `data: ${JSON.stringify({ delta: `**推荐回复文案**：针对「${body.question}」，我们计划本周三前完成联调。` })}\n\n` +
          `data: {"done": true}\n\n`;
        return new Response(sseBody, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("opens AI 快速回答 tab, starts remote listening, auto-answers incoming WS transcript, and supports manual send", async () => {
    render(<App />);

    const tab = await screen.findByText("AI 快速回答");
    fireEvent.click(tab);

    const listenBtn = (await screen.findByText("开启远程监听")).closest("button")!;
    fireEvent.click(listenBtn);
    await waitFor(() =>
      expect(screen.getByText("停止远程监听").closest("button")).toBeInTheDocument(),
    );

    // Context switch is disabled when no meeting is loaded.
    const contextSwitch = screen.getByLabelText("结合当前会议内容开关");
    expect(contextSwitch).toBeDisabled();

    // Simulate backend pushing a remote ASR utterance via WebSocket.
    const transcriptPayload = JSON.stringify({
      topic: "quick_answer.transcript",
      payload: {
        utterance_id: "qa_utt_1",
        text: "When will the backend API integration be ready?",
        start_ms: 1000,
        end_ms: 3200,
        duration_ms: 2200,
        created_at: "2026-12-09T10:30:00Z",
      },
    });
    act(() => {
      sockets.forEach((s) => s.onmessage?.({ data: transcriptPayload }));
    });

    const matches = await screen.findAllByText("When will the backend API integration be ready?");
    expect(matches.length).toBeGreaterThanOrEqual(2);
    expect(await screen.findByText(/我们计划本周三前完成联调/)).toBeInTheDocument();
    expect(screen.getByText("复制文案").closest("button")).not.toBeDisabled();

    // Manual input send also works cleanly.
    const input = screen.getByPlaceholderText(/也可以直接输入或编辑对方的问题/);
    fireEvent.change(input, { target: { value: "风险点有哪些？" } });
    fireEvent.click(screen.getByText("发送给 AI").closest("button")!);
    expect(await screen.findByText(/针对「风险点有哪些？」/)).toBeInTheDocument();

    fireEvent.click(screen.getByText("停止远程监听").closest("button")!);
    await waitFor(() =>
      expect(screen.getByText("开启远程监听").closest("button")).toBeInTheDocument(),
    );
  }, 30000);

  it("retries failed quick-answer card in-place without leaving duplicate error cards and supports removing a single card", async () => {
    let failNextStream = true;
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/mcp")) {
        return new Response(JSON.stringify({ enabled: true, http_url: "http://127.0.0.1:8765/mcp" }), {
          status: 200,
        });
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings: [] }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/status")) {
        return new Response(JSON.stringify({ listening: false, mode: null }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/stream") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        if (failNextStream) {
          failNextStream = false;
          return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
        }
        const sseBody =
          `data: ${JSON.stringify({ delta: `**推荐回复文案**：针对「${body.question}」的原地重答结果。` })}\n\n` +
          `data: {"done": true}\n\n`;
        return new Response(sseBody, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      return new Response("{}", { status: 200 });
    });

    render(<App />);
    fireEvent.click(await screen.findByText("AI 快速回答"));

    const input = await screen.findByPlaceholderText(/也可以直接输入或编辑对方的问题/);
    fireEvent.change(input, { target: { value: "前端事件委托是什么" } });
    fireEvent.click(screen.getByText("发送给 AI").closest("button")!);

    expect(await screen.findByText("Not Found")).toBeInTheDocument();

    // Retry the failed card in-place.
    fireEvent.click(screen.getByRole("button", { name: /重\s*答/ }));

    expect(await screen.findByText(/针对「前端事件委托是什么」的原地重答结果/)).toBeInTheDocument();
    expect(screen.queryByText("Not Found")).not.toBeInTheDocument();
    expect(screen.getAllByText("对方提问")).toHaveLength(1);

    // Single-card deletion removes that card cleanly.
    fireEvent.click(screen.getByRole("button", { name: "删除回答卡片" }));
    await waitFor(() => {
      expect(screen.queryByText("前端事件委托是什么")).not.toBeInTheDocument();
    });
  }, 30000);

  it("allows editing and saving custom quick-answer role persona and injects it into stream requests", async () => {
    const streamBodies: Array<Record<string, unknown>> = [];
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/mcp")) {
        return new Response(JSON.stringify({ enabled: true, http_url: "http://127.0.0.1:8765/mcp" }), {
          status: 200,
        });
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings: [] }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/status")) {
        return new Response(JSON.stringify({ listening: false, mode: null }), { status: 200 });
      }
      if (url.includes("/api/quick-answer/config") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        return new Response(
          JSON.stringify({
            ok: true,
            role_name: body.role_name || "",
            role_prompt: body.role_prompt || "",
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/quick-answer/stream") && method === "POST") {
        const body = JSON.parse(String(init?.body || "{}"));
        streamBodies.push(body);
        const sseBody =
          `data: ${JSON.stringify({ delta: `**推荐回复文案**：以「${body.role_name || "通用"}」视角回答完成。` })}\n\n` +
          `data: {"done": true}\n\n`;
        return new Response(sseBody, {
          status: 200,
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      return new Response("{}", { status: 200 });
    });

    render(<App />);
    fireEvent.click(await screen.findByText("AI 快速回答"));

    const roleTrigger = await screen.findByRole("button", { name: "设置 AI 快速回答角色定位" });
    expect(roleTrigger).toHaveTextContent("通用快速回答 · 设置角色");
    fireEvent.click(roleTrigger);

    const nameInput = await screen.findByPlaceholderText(/资深前端工程师/);
    const promptInput = screen.getByPlaceholderText(/React\/TypeScript 经验/);
    fireEvent.change(nameInput, { target: { value: "资深前端工程师" } });
    fireEvent.change(promptInput, { target: { value: "正在面试，请用第一人称实战口吻作答。" } });
    fireEvent.click(screen.getByRole("button", { name: /保\s*存\s*设\s*定/ }));

    await waitFor(
      () => {
        expect(screen.getByRole("button", { name: "设置 AI 快速回答角色定位" })).toHaveTextContent(
          "角色：资深前端工程师",
        );
      },
      { timeout: 5000 },
    );

    const draftInput = screen.getByPlaceholderText(/也可以直接输入或编辑对方的问题/);
    fireEvent.change(draftInput, { target: { value: "什么是盒模型？" } });
    fireEvent.click(screen.getByText("发送给 AI").closest("button")!);

    expect(await screen.findByText(/以「资深前端工程师」视角回答完成/)).toBeInTheDocument();
    expect(streamBodies[0]).toMatchObject({
      question: "什么是盒模型？",
      role_name: "资深前端工程师",
      role_prompt: "正在面试，请用第一人称实战口吻作答。",
    });
  }, 30000);
});
