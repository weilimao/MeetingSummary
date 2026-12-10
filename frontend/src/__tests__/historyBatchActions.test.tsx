import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { HistoryPanel } from "../components/history/HistoryPanel";
import type { MeetingListItem } from "../types/meeting";

function buildMockMeetings(): MeetingListItem[] {
  return [
    {
      meeting_id: "mtg_content_1",
      title: "需求对齐会",
      status: "ended",
      is_actually_running: false,
      started_at: "2026-12-09T09:00:00Z",
      ended_at: "2026-12-09T09:30:00Z",
      turn_count: 20,
      incremental_summary_count: 1,
      final_summary_count: 1,
      has_incremental_summary: true,
      has_final_summary: true,
    },
    {
      meeting_id: "mtg_empty_2",
      title: "空录音测试",
      status: "ended",
      is_actually_running: false,
      started_at: "2026-12-09T08:00:00Z",
      ended_at: "2026-12-09T08:01:00Z",
      turn_count: 0,
      incremental_summary_count: 0,
      final_summary_count: 0,
      has_incremental_summary: false,
      has_final_summary: false,
    },
    {
      meeting_id: "mtg_live_3",
      title: "进行中会议",
      status: "running",
      is_actually_running: true,
      started_at: "2026-12-09T10:00:00Z",
      ended_at: null,
      turn_count: 5,
      incremental_summary_count: 0,
      final_summary_count: 0,
      has_incremental_summary: false,
      has_final_summary: false,
    },
  ];
}

describe("HistoryPanel toggle select-all and batch delete with confirm modal", () => {
  it("supports toggling select-all checkbox without select-all-content or invert buttons", () => {
    const meetings = buildMockMeetings();

    render(
      <HistoryPanel
        meetings={meetings}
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
        onRenameMeeting={vi.fn()}
        onDeleteMeeting={vi.fn()}
        onPreviewMerged={vi.fn()}
        onMergeAndAsk={vi.fn()}
        onImportFiles={vi.fn()}
      />,
    );

    expect(screen.getByText("已选 0 场")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /全选有内容/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /反\s*选/ })).not.toBeInTheDocument();

    // 1. Toggle "全选" checkbox ON (all 3 including empty) -> click again to toggle OFF
    const selectAllCheckbox = screen.getByRole("checkbox", { name: "全选" });
    fireEvent.click(selectAllCheckbox);
    expect(screen.getByText("已选 3 场")).toBeInTheDocument();
    expect(selectAllCheckbox).toBeChecked();

    fireEvent.click(selectAllCheckbox);
    expect(screen.getByText("已选 0 场")).toBeInTheDocument();
    expect(selectAllCheckbox).not.toBeChecked();

    // 2. Partial select then click "全选" -> selects all -> click again -> unselects all
    fireEvent.click(screen.getByLabelText("选择合并 需求对齐会"));
    expect(screen.getByText("已选 1 场")).toBeInTheDocument();
    fireEvent.click(selectAllCheckbox);
    expect(screen.getByText("已选 3 场")).toBeInTheDocument();
    fireEvent.click(selectAllCheckbox);
    expect(screen.getByText("已选 0 场")).toBeInTheDocument();
  }, 25000);

  it("requires confirmation modal before batch deleting and skips live meetings", async () => {
    const meetings = buildMockMeetings();
    const onDeleteMeetings = vi.fn(async (ids: string[]) => ({
      deletedIds: ids,
      failedCount: 0,
    }));

    render(
      <HistoryPanel
        meetings={meetings}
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
        onRenameMeeting={vi.fn()}
        onDeleteMeeting={vi.fn()}
        onDeleteMeetings={onDeleteMeetings}
        onPreviewMerged={vi.fn()}
        onMergeAndAsk={vi.fn()}
        onImportFiles={vi.fn()}
      />,
    );

    // Select all 3 (2 ended + 1 live)
    fireEvent.click(screen.getByRole("checkbox", { name: "全选" }));
    expect(screen.getByText("已选 3 场")).toBeInTheDocument();

    const batchDeleteBtn = screen.getByRole("button", { name: /批量删除 \(2\)/ });
    fireEvent.click(batchDeleteBtn);

    // Confirm modal opens; delete callback is NOT called yet
    expect(await screen.findByText("确认批量删除 2 场会议记录？")).toBeInTheDocument();
    expect(
      screen.getByText("勾选列表中包含 1 场正在监听中的会议，本次将自动跳过并保留。"),
    ).toBeInTheDocument();
    expect(onDeleteMeetings).not.toHaveBeenCalled();

    // Cancel closes modal without deleting
    fireEvent.click(screen.getByRole("button", { name: /^取\s*消$/ }));
    await waitFor(() => {
      expect(screen.queryByText("确认批量删除 2 场会议记录？")).not.toBeInTheDocument();
    });
    expect(onDeleteMeetings).not.toHaveBeenCalled();

    // Open again and confirm delete
    fireEvent.click(batchDeleteBtn);
    const confirmBtn = await screen.findByRole("button", { name: /确认删除 \(2 场\)/ });
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(onDeleteMeetings).toHaveBeenCalledTimes(1);
      expect(onDeleteMeetings).toHaveBeenCalledWith(["mtg_content_1", "mtg_empty_2"]);
      expect(screen.queryByText("确认批量删除 2 场会议记录？")).not.toBeInTheDocument();
    });

    // Only the skipped live meeting remains selected
    expect(screen.getByText("已选 1 场")).toBeInTheDocument();
  }, 25000);
});
