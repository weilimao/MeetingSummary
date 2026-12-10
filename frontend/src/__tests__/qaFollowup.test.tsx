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
    summary_interval_seconds: 60,
    summary_detail_level: "detailed",
    enable_incremental_summary: true,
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
};

describe("Summary Q&A follow-up mode", () => {
  let qaRequests: Array<{ url: string; body: Record<string, unknown> }>;

  beforeEach(() => {
    qaRequests = [];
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
        meeting_id: "mtg_qa_1",
        title: "架构评审会",
        status: "ended",
        is_actually_running: false,
        started_at: "2026-12-10T09:00:00Z",
        ended_at: "2026-12-10T09:30:00Z",
        turn_count: 2,
        incremental_summary_count: 0,
        final_summary_count: 1,
        has_incremental_summary: false,
        has_final_summary: true,
      },
    ];

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings/mtg_qa_1/qa/stream") && method === "POST") {
        const parsed = JSON.parse(String(init?.body || "{}"));
        qaRequests.push({ url, body: parsed });
        const reply =
          qaRequests.length === 1
            ? "张工负责接口开发。"
            : "结合上下文：张工周四前完成接口联调。";
        const sse = `data: ${JSON.stringify({ delta: reply })}\n\ndata: {"done":true}\n\n`;
        return new Response(sse, { status: 200, headers: { "Content-Type": "text/event-stream" } });
      }
      if (url.includes("/api/meetings/mtg_qa_1") && method === "GET") {
        return new Response(
          JSON.stringify({
            meeting: meetings[0],
            is_actually_running: false,
            turns: [
              {
                turn_id: "t1",
                meeting_id: "mtg_qa_1",
                channel: "remote_loopback",
                speaker_id: "r1",
                speaker_name: "张工",
                speaker_role: "后端",
                text: "我周四前完成接口联调。",
                start_ms: 0,
                end_ms: 2000,
              },
            ],
            summaries: [
              {
                meeting_id: "mtg_qa_1",
                is_incremental: false,
                content_markdown: "## 结论\n张工周四前完成接口联调。",
                model_used: "gpt-4o-mini",
                turn_count_covered: 1,
                created_at: "2026-12-10T09:30:00Z",
              },
            ],
            latest_final_summary: {
              meeting_id: "mtg_qa_1",
              is_incremental: false,
              content_markdown: "## 结论\n张工周四前完成接口联调。",
              model_used: "gpt-4o-mini",
              turn_count_covered: 1,
              created_at: "2026-12-10T09:30:00Z",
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

  it("supports switching to followup mode, sends conversation history, and starts a new chat", async () => {
    render(<App />);

    fireEvent.click(await screen.findByText("历史记录"));
    fireEvent.click(await screen.findByText("总结详情"));
    expect(await screen.findByText("我周四前完成接口联调。")).toBeInTheDocument();

    // Switch to 追问模式
    fireEvent.click(screen.getByText("追问模式"));
    expect(screen.getByText("结合前序问答上下文继续追问")).toBeInTheDocument();

    // Round 1
    const input1 = screen.getByPlaceholderText(
      "开启多轮追问：先提第一个问题，后续可结合上下文接着问",
    ) as HTMLInputElement;
    fireEvent.change(input1, { target: { value: "谁负责接口？" } });
    fireEvent.click(screen.getByText("提问"));

    expect(await screen.findByText("张工负责接口开发。")).toBeInTheDocument();
    expect(qaRequests).toHaveLength(1);
    expect(qaRequests[0].body.history).toEqual([]);

    // Round 2 (follow-up)
    const input2 = screen.getByPlaceholderText(
      "结合上一轮上下文继续追问（例如：那其中谁的优先级最高？）",
    ) as HTMLInputElement;
    fireEvent.change(input2, { target: { value: "他什么时候完成？" } });
    fireEvent.click(screen.getByText("追问"));

    expect(await screen.findByText("结合上下文：张工周四前完成接口联调。")).toBeInTheDocument();
    expect(screen.getByText("张工负责接口开发。")).toBeInTheDocument();
    expect(screen.getByText("追问对话 · 2 轮")).toBeInTheDocument();
    expect(screen.getByText("追问 #2")).toBeInTheDocument();
    expect(qaRequests).toHaveLength(2);
    expect(qaRequests[1].body.history).toEqual([
      { role: "user", content: "谁负责接口？" },
      { role: "assistant", content: "张工负责接口开发。" },
    ]);

    // Click 新对话 resets conversation context
    fireEvent.click(screen.getByText("新对话"));
    await waitFor(() => {
      expect(screen.queryByText("张工负责接口开发。")).not.toBeInTheDocument();
      expect(screen.queryByText("追问对话 · 2 轮")).not.toBeInTheDocument();
    });
  }, 20000);
});
