import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import {
  formatDefaultMeetingTitle,
  formatDurationLabel,
  formatMeetingTimeRange,
  groupMeetingsByDate,
  isDefaultMeetingTitle,
} from "../utils/format";

describe("format helpers and HistoryPanel enhancements", () => {
  it("formats default titles, duration labels, time ranges, and date groups", () => {
    const sample = new Date(2026, 11, 9, 18, 24);
    const title = formatDefaultMeetingTitle(sample);
    expect(title).toBe("会议 2026-12-09 18:24");
    expect(isDefaultMeetingTitle(title)).toBe(true);
    expect(isDefaultMeetingTitle("AI 会议纪要")).toBe(true);
    expect(isDefaultMeetingTitle("项目评审")).toBe(false);

    expect(
      formatDurationLabel("2026-12-09T10:00:00Z", "2026-12-09T10:38:00Z"),
    ).toBe("38 分钟");
    expect(
      formatDurationLabel("2026-12-09T10:00:00Z", "2026-12-09T10:00:25Z"),
    ).toBe("< 1 分钟");

    const sameDayRange = formatMeetingTimeRange(
      "2026-12-09T10:00:00Z",
      "2026-12-09T10:30:00Z",
    );
    expect(sameDayRange.split("~")).toHaveLength(2);

    const groups = groupMeetingsByDate(
      [
        { started_at: "2026-12-09T09:00:00" },
        { started_at: "2026-12-08T15:00:00" },
        { started_at: "2026-12-05T11:00:00" },
      ],
      new Date(2026, 11, 9, 12, 0),
    );
    expect(groups.map((g) => g.label)).toEqual([
      "2026-12-09 · 今天",
      "2026-12-08 · 昨天",
      "2026-12-05",
    ]);
  });
});

describe("HistoryPanel filtering and live meeting.title_updated sync", () => {
  let wsInstance: { onmessage: ((ev: { data: string }) => void) | null; close: () => void } | null = null;

  beforeEach(() => {
    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1440 });
    wsInstance = null;
    vi.stubGlobal(
      "WebSocket",
      class {
        onmessage: ((ev: { data: string }) => void) | null = null;
        onclose = null;
        constructor() {
          // eslint-disable-next-line @typescript-eslint/no-this-alias
          wsInstance = this;
        }
        close() {}
      },
    );

    const meetings = [
      {
        meeting_id: "mtg_1",
        title: "会议 2026-12-09 18:00",
        status: "ended",
        is_actually_running: false,
        started_at: "2026-12-09T10:00:00Z",
        ended_at: "2026-12-09T10:25:00Z",
        turn_count: 14,
        incremental_summary_count: 1,
        final_summary_count: 1,
        has_incremental_summary: true,
        has_final_summary: true,
      },
      {
        meeting_id: "mtg_2",
        title: "空录音测试",
        status: "ended",
        is_actually_running: false,
        started_at: "2026-12-08T08:00:00Z",
        ended_at: "2026-12-08T08:01:00Z",
        turn_count: 0,
        incremental_summary_count: 0,
        final_summary_count: 0,
        has_incremental_summary: false,
        has_final_summary: false,
      },
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method || "GET";
        if (url.includes("/api/config/voiceprints")) {
          return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
        }
        if (url.includes("/api/config/mcp")) {
          return new Response(JSON.stringify({}), { status: 200 });
        }
        if (url.includes("/api/config")) {
          return new Response(
            JSON.stringify({
              runtime_mode: "light_cpu",
              capabilities: {},
              models: { asr_ready: true, speaker_ready: true, vad_ready: true },
              asr: { language: "zh_en", language_presets: [] },
              llm: { active_profile: "openai_default", summary_detail_level: "detailed", detail_level_presets: [], profiles: {} },
              speaker: {},
              audio: { enable_mic: true, enable_loopback: true },
            }),
            { status: 200 },
          );
        }
        if (url.includes("/api/meetings/active")) {
          return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), { status: 200 });
        }
        if (url.includes("/api/meetings/start") && method === "POST") {
          return new Response(
            JSON.stringify({
              meeting: {
                meeting_id: "mtg_1",
                title: "会议 2026-12-09 18:00",
                status: "running",
                started_at: "2026-12-09T10:00:00Z",
              },
              audio_devices: {},
              audio_channels: { enable_mic: true, enable_loopback: true },
            }),
            { status: 200 },
          );
        }
        if (url.includes("/api/meetings/stop") && method === "POST") {
          return new Response(
            JSON.stringify({
              meeting: meetings[0],
              saved: true,
              turn_count: 14,
              incremental_summary_count: 1,
              final_summary_count: 1,
              auto_naming_scheduled: true,
            }),
            { status: 200 },
          );
        }
        if (url.includes("/api/meetings/mtg_1") && method === "GET") {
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
        if (url.includes("/api/meetings")) {
          return new Response(JSON.stringify({ meetings }), { status: 200 });
        }
        return new Response(JSON.stringify({ ok: true }), { status: 200 });
      }),
    );
  });

  it("filters history cards and updates title in real time on meeting.title_updated WS event", async () => {
    render(<App />);

    // Start & stop -> auto_naming_scheduled banner appears
    fireEvent.click(await screen.findByRole("button", { name: /开始监听/ }));
    fireEvent.click(await screen.findByRole("button", { name: /停止监听/ }));

    expect(
      await screen.findByText(/正在由 AI 总结生成会议名称/),
    ).toBeInTheDocument();

    // Switch to History tab & verify date grouping, duration badge, and filters
    fireEvent.click(screen.getAllByText("历史记录")[0]);
    expect(await screen.findByText("共 2 场")).toBeInTheDocument();
    expect(screen.getByText("25 分钟")).toBeInTheDocument();
    expect(screen.getByText("暂无内容")).toBeInTheDocument();

    // Emit WS meeting.title_updated -> updates history card, top input, and save banner
    expect(wsInstance).not.toBeNull();
    wsInstance?.onmessage?.({
      data: JSON.stringify({
        topic: "meeting.title_updated",
        payload: {
          meeting_id: "mtg_1",
          title: "高内聚架构重构方案评审",
          source: "ai_auto",
        },
      }),
    });

    await waitFor(() => {
      expect(screen.getByText("高内聚架构重构方案评审")).toBeInTheDocument();
      expect((screen.getByPlaceholderText("输入会议主题...") as HTMLInputElement).value).toBe(
        "高内聚架构重构方案评审",
      );
      expect(screen.queryByText(/正在由 AI 总结生成会议名称/)).not.toBeInTheDocument();
    });

    // Search & filter
    const searchInput = screen.getByLabelText("搜索历史会议名称");
    fireEvent.change(searchInput, { target: { value: "空录音" } });
    expect(screen.getByText("空录音测试")).toBeInTheDocument();
    expect(screen.queryByText("高内聚架构重构方案评审")).not.toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "" } });
    fireEvent.click(screen.getByText("含纪要"));
    expect(screen.getByText("高内聚架构重构方案评审")).toBeInTheDocument();
    expect(screen.queryByText("空录音测试")).not.toBeInTheDocument();
  }, 20000);

  it("clears auto-naming indicator on meeting.auto_naming_finished WS event", async () => {
    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: /开始监听/ }));
    fireEvent.click(await screen.findByRole("button", { name: /停止监听/ }));

    expect(
      await screen.findByText(/正在由 AI 总结生成会议名称/),
    ).toBeInTheDocument();

    expect(wsInstance).not.toBeNull();
    wsInstance?.onmessage?.({
      data: JSON.stringify({
        topic: "meeting.auto_naming_finished",
        payload: {
          meeting_id: "mtg_1",
          status: "failed",
          reason: "error",
        },
      }),
    });

    await waitFor(() => {
      expect(screen.queryByText(/正在由 AI 总结生成会议名称/)).not.toBeInTheDocument();
      expect(screen.getByText(/已保存「会议 2026-12-09 18:00」/)).toBeInTheDocument();
    });
  }, 20000);

  it("does not revert saveBanner to autoNaming when title updates while stop post-load is pending", async () => {
    let resolveDetailAfterStop: ((res: Response) => void) | null = null;
    const baseFetch = globalThis.fetch as ReturnType<typeof vi.fn>;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method || "GET";
        if (url.includes("/api/meetings/mtg_1") && method === "GET" && !resolveDetailAfterStop) {
          // Delay post-stop getDetail so WS meeting.title_updated arrives mid-flight.
          return await new Promise<Response>((resolve) => {
            resolveDetailAfterStop = resolve;
          });
        }
        return baseFetch(input, init);
      }),
    );

    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /开始监听/ }));
    fireEvent.click(await screen.findByRole("button", { name: /停止监听/ }));

    await waitFor(() => {
      expect(resolveDetailAfterStop).not.toBeNull();
    });

    wsInstance?.onmessage?.({
      data: JSON.stringify({
        topic: "meeting.title_updated",
        payload: {
          meeting_id: "mtg_1",
          title: "极速命名竞态保护测试会",
          source: "ai_auto",
        },
      }),
    });

    resolveDetailAfterStop!(
      new Response(
        JSON.stringify({
          meeting: {
            meeting_id: "mtg_1",
            title: "极速命名竞态保护测试会",
            status: "ended",
            is_actually_running: false,
            started_at: "2026-12-09T10:00:00Z",
            ended_at: "2026-12-09T10:25:00Z",
          },
          is_actually_running: false,
          turns: [],
          summaries: [],
          latest_final_summary: null,
          latest_incremental_summary: null,
        }),
        { status: 200 },
      ),
    );

    await waitFor(() => {
      expect(screen.getByText(/已保存「极速命名竞态保护测试会」/)).toBeInTheDocument();
      expect(screen.queryByText(/正在由 AI 总结生成会议名称/)).not.toBeInTheDocument();
    });
  }, 20000);
});
