import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HistoryPanel } from "../components/history/HistoryPanel";
import { ShareMeetingMcpModal } from "../components/modals/ShareMeetingMcpModal";
import type { MeetingListItem } from "../types/meeting";
import { buildMeetingMcpPrompt, getMeetingMcpOptions } from "../utils/mcpPrompt";

function makeMeeting(overrides: Partial<MeetingListItem> = {}): MeetingListItem {
  return {
    meeting_id: "mtg_share_01",
    title: "盾元监控大屏项目级多施工日计划交互改造",
    status: "ended",
    is_actually_running: false,
    started_at: "2026-12-13T14:39:03+08:00",
    ended_at: "2026-12-13T14:55:22+08:00",
    turn_count: 253,
    incremental_summary_count: 11,
    final_summary_count: 0,
    has_incremental_summary: true,
    has_final_summary: false,
    ...overrides,
  };
}

describe("mcpPrompt helpers", () => {
  it("computes availability for incremental, final, and transcript options", () => {
    const partial = makeMeeting();
    const opts = getMeetingMcpOptions(partial);
    expect(opts.map((o) => [o.kind, o.available, o.availabilityBadge])).toEqual([
      ["incremental", true, "已生成 11 次"],
      ["final", false, "暂无内容"],
      ["transcript", true, "共 253 条发言"],
    ]);

    const empty = makeMeeting({
      has_incremental_summary: false,
      incremental_summary_count: 0,
      has_final_summary: false,
      final_summary_count: 0,
      turn_count: 0,
    });
    expect(getMeetingMcpOptions(empty).every((o) => !o.available)).toBe(true);
  });

  it("builds MCP prompts with exact tool names, meeting_id, and pagination hint for long transcripts", () => {
    const meeting = makeMeeting({
      has_final_summary: true,
      final_summary_count: 1,
      turn_count: 643,
    });

    const incPrompt = buildMeetingMcpPrompt(meeting, "incremental");
    expect(incPrompt).toContain("ai-meeting-summary");
    expect(incPrompt).toContain("增量会议纪要");
    expect(incPrompt).toContain("get_meeting_summary");
    expect(incPrompt).toContain('"summary_type": "incremental"');
    expect(incPrompt).toContain("meeting://mtg_share_01/summary/incremental");

    const finalPrompt = buildMeetingMcpPrompt(meeting, "final");
    expect(finalPrompt).toContain("完整会议纪要");
    expect(finalPrompt).toContain('"summary_type": "final"');
    expect(finalPrompt).toContain("meeting://mtg_share_01/summary/final");

    const transcriptPrompt = buildMeetingMcpPrompt(meeting, "transcript");
    expect(transcriptPrompt).toContain("逐字稿");
    expect(transcriptPrompt).toContain("get_meeting_transcript");
    expect(transcriptPrompt).toContain('"meeting_id": "mtg_share_01"');
    expect(transcriptPrompt).toContain("共 643 条发言");
    expect(transcriptPrompt).toContain("offset");
  });
});

describe("ShareMeetingMcpModal & HistoryPanel integration", () => {
  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  const originalSecureContext = Object.getOwnPropertyDescriptor(window, "isSecureContext");

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    if (originalClipboard) {
      Object.defineProperty(navigator, "clipboard", originalClipboard);
    } else {
      Reflect.deleteProperty(navigator, "clipboard");
    }
    if (originalSecureContext) {
      Object.defineProperty(window, "isSecureContext", originalSecureContext);
    }
  });

  function stubClipboard(writeTextImpl: ReturnType<typeof vi.fn>) {
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextImpl },
      configurable: true,
    });
  }

  it("opens modal from HistoryPanel card, disables missing options, and copies prompts for available ones", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    stubClipboard(writeText);
    const onNotifySuccess = vi.fn();

    render(
      <HistoryPanel
        meetings={[makeMeeting()]}
        currentMeetingId={null}
        mergedLoading={false}
        preferKind="auto"
        sourceOverrides={{}}
        onChangePreferKind={vi.fn()}
        onChangeSourceOverride={vi.fn()}
        onRefresh={vi.fn()}
        onOpenSummary={vi.fn()}
        onOpenTranscript={vi.fn()}
        onExportMeeting={vi.fn()}
        onRenameMeeting={vi.fn().mockResolvedValue(undefined)}
        onDeleteMeeting={vi.fn().mockResolvedValue(undefined)}
        onPreviewMerged={vi.fn()}
        onMergeAndAsk={vi.fn()}
        onImportFiles={vi.fn().mockResolvedValue({ ok: true, imported: [], errors: [] })}
        onNotifySuccess={onNotifySuccess}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /告诉 AI/ }));

    expect(await screen.findByText("将本次会议通过 MCP 告诉 AI")).toBeInTheDocument();

    const optionGroup = screen.getByRole("group", {
      name: "选择要通过 MCP 告诉 AI 的会议内容",
    });
    const incBtn = within(optionGroup).getByRole("button", { name: /增量会议纪要/ });
    const finalBtn = within(optionGroup).getByRole("button", { name: /完整会议纪要/ });
    const transcriptBtn = within(optionGroup).getByRole("button", { name: /逐字稿/ });

    expect(incBtn).toBeEnabled();
    expect(finalBtn).toBeDisabled();
    expect(transcriptBtn).toBeEnabled();

    fireEvent.click(finalBtn);
    expect(writeText).not.toHaveBeenCalled();

    fireEvent.click(incBtn);
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(1);
    });
    expect(String(writeText.mock.calls[0][0])).toContain('"summary_type": "incremental"');
    expect(onNotifySuccess).toHaveBeenCalledWith("已复制「增量会议纪要」MCP 提示词，可直接发送给 AI");
    expect(await screen.findByText("已复制")).toBeInTheDocument();

    fireEvent.click(transcriptBtn);
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledTimes(2);
    });
    expect(String(writeText.mock.calls[1][0])).toContain("get_meeting_transcript");
    expect(onNotifySuccess).toHaveBeenCalledWith("已复制「逐字稿」MCP 提示词，可直接发送给 AI");
  });

  it("disables all three options for empty meeting and shows manual copy fallback if clipboard fails", async () => {
    const emptyMeeting = makeMeeting({
      meeting_id: "mtg_empty",
      title: "空会议",
      has_incremental_summary: false,
      incremental_summary_count: 0,
      has_final_summary: false,
      final_summary_count: 0,
      turn_count: 0,
    });

    const { rerender } = render(
      <ShareMeetingMcpModal
        open={true}
        meeting={emptyMeeting}
        onCancel={vi.fn()}
      />,
    );

    expect(screen.getByText("当前会议暂无可供读取的内容")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /增量会议纪要/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /完整会议纪要/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /逐字稿/ })).toBeDisabled();

    const writeTextFail = vi.fn().mockRejectedValue(new Error("clipboard blocked"));
    stubClipboard(writeTextFail);
    document.execCommand = vi.fn().mockReturnValue(false);
    const onNotifyError = vi.fn();

    rerender(
      <ShareMeetingMcpModal
        open={true}
        meeting={makeMeeting({ has_final_summary: true, final_summary_count: 1 })}
        onCancel={vi.fn()}
        onNotifyError={onNotifyError}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /完整会议纪要/ }));

    await waitFor(() => {
      expect(onNotifyError).toHaveBeenCalledWith(
        "自动复制「完整会议纪要」提示词失败，请手动全选下方内容复制",
      );
    });
    expect(screen.getByText(/「完整会议纪要」提示词内容/)).toBeInTheDocument();
  });
});
