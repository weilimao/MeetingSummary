import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function createMockConfig(enableIncremental = true) {
  return {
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
      enable_incremental_summary: enableIncremental,
      summary_interval_seconds: 90,
      summary_min_new_turns: 12,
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
  };
}

describe("Incremental summary switch and stop-time flush UI", () => {
  let mockConfig: ReturnType<typeof createMockConfig>;
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mockConfig = createMockConfig(true);
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1440 });
    vi.stubGlobal(
      "WebSocket",
      class {
        onmessage = null;
        onclose = null;
        close() {}
      },
    );

    const activeDetail = {
      meeting: {
        meeting_id: "mtg_live_1",
        title: "需求对齐会",
        status: "ended",
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:15:00Z",
      },
      is_actually_running: false,
      turns: [],
      summaries: [
        {
          meeting_id: "mtg_live_1",
          is_incremental: true,
          content_markdown: "### 增量时段\n- 结束监听自动生成最后一次增量纪要",
          model_used: "gpt-4o-mini",
          provider_used: "openai",
          turn_count_covered: 3,
          created_at: "2026-12-09T10:15:00Z",
        },
      ],
      latest_final_summary: null,
      latest_incremental_summary: {
        meeting_id: "mtg_live_1",
        is_incremental: true,
        content_markdown: "### 增量时段\n- 结束监听自动生成最后一次增量纪要",
        model_used: "gpt-4o-mini",
        provider_used: "openai",
        turn_count_covered: 3,
        created_at: "2026-12-09T10:15:00Z",
      },
    };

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
      if (url.includes("/api/config/summary") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        if (typeof body.enable_incremental_summary === "boolean") {
          mockConfig.llm.enable_incremental_summary = body.enable_incremental_summary;
        }
        if (typeof body.summary_interval_seconds === "number") {
          mockConfig.llm.summary_interval_seconds = body.summary_interval_seconds;
        }
        if (typeof body.summary_min_new_turns === "number") {
          mockConfig.llm.summary_min_new_turns = body.summary_min_new_turns;
        }
        return new Response(
          JSON.stringify({
            ok: true,
            summary_detail_level: mockConfig.llm.summary_detail_level,
            enable_incremental_summary: mockConfig.llm.enable_incremental_summary,
            summary_interval_seconds: mockConfig.llm.summary_interval_seconds,
            summary_min_new_turns: mockConfig.llm.summary_min_new_turns,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), {
          status: 200,
        });
      }
      if (url.includes("/api/meetings/start") && method === "POST") {
        return new Response(
          JSON.stringify({
            meeting: {
              meeting_id: "mtg_live_1",
              title: "需求对齐会",
              status: "running",
              started_at: "2026-12-09T10:00:00Z",
            },
            audio_devices: {},
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/stop") && method === "POST") {
        return new Response(
          JSON.stringify({
            meeting: activeDetail.meeting,
            saved: true,
            turn_count: 3,
            incremental_summary_count: 1,
            final_summary_count: 0,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/meetings/mtg_live_1")) {
        return new Response(JSON.stringify(activeDetail), { status: 200 });
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings: [] }), { status: 200 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  it("defaults incremental switch to ON, toggles via API, and disables manual incremental button when OFF", async () => {
    render(<App />);

    const incSwitch = await screen.findByRole("switch", { name: "增量生成会议纪要开关" });
    expect(incSwitch).toHaveAttribute("aria-checked", "true");

    // Start meeting so manual buttons become active.
    fireEvent.click(screen.getByRole("button", { name: /开始监听/ }));
    await waitFor(() => expect(screen.getByRole("button", { name: /停止监听/ })).toBeInTheDocument());

    const manualIncBtn = screen.getByRole("button", { name: /实时增量纪要/ });
    expect(manualIncBtn).not.toBeDisabled();

    // Turn incremental generation OFF -> persists via PUT /api/config/summary and disables manual button.
    fireEvent.click(incSwitch);
    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([u, init]) => String(u).includes("/api/config/summary") && init?.method === "PUT",
      );
      expect(putCall).toBeDefined();
      expect(JSON.parse(String(putCall?.[1]?.body))).toEqual({ enable_incremental_summary: false });
      expect(incSwitch).toHaveAttribute("aria-checked", "false");
      expect(manualIncBtn).toBeDisabled();
    });

    // Turn it back ON -> re-enables manual button.
    fireEvent.click(incSwitch);
    await waitFor(() => {
      expect(incSwitch).toHaveAttribute("aria-checked", "true");
      expect(manualIncBtn).not.toBeDisabled();
    });

    // Stop listening -> loads final incremental summary returned after stop.
    fireEvent.click(screen.getByRole("button", { name: /停止监听/ }));
    await waitFor(() => {
      expect(screen.getByText(/增量纪要 1 次/)).toBeInTheDocument();
      expect(screen.getByText(/结束监听自动生成最后一次增量纪要/)).toBeInTheDocument();
    });
  }, 30000);

  it("allows configuring min new turns and interval via workbench popover", async () => {
    render(<App />);

    const triggerBtn = await screen.findByRole("button", { name: "增量触发设置" });
    fireEvent.click(triggerBtn);

    const minTurnsInput = await screen.findByRole("spinbutton", { name: "最低新增发言条数" });
    const intervalInput = screen.getByRole("spinbutton", { name: "最小触发间隔" });
    expect(minTurnsInput).toHaveValue("12");
    expect(intervalInput).toHaveValue("90");

    fireEvent.change(minTurnsInput, { target: { value: "16" } });
    fireEvent.change(intervalInput, { target: { value: "120" } });
    fireEvent.click(screen.getByRole("button", { name: /保存触发策略/ }));

    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([u, init]) => String(u).includes("/api/config/summary") && init?.method === "PUT",
      );
      expect(putCall).toBeDefined();
      expect(JSON.parse(String(putCall?.[1]?.body))).toEqual({
        summary_interval_seconds: 120,
        summary_min_new_turns: 16,
      });
    });
  }, 30000);
});
