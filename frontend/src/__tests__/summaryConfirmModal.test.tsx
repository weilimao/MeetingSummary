import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SummaryHeaderControls } from "../components/summary/SummaryHeaderControls";

describe("SummaryHeaderControls full-summary confirmation modal", () => {
  it("opens confirmation modal instead of triggering summary directly, cancels cleanly, and triggers on confirm", async () => {
    const onRunSummary = vi.fn();

    render(
      <SummaryHeaderControls
        hasMeeting={true}
        meetingTitle="企业级/项目级重点盯控优化"
        turnCount={643}
        hasExistingFinal={false}
        isSummarizing={false}
        enableIncrementalSummary={true}
        incrementalSwitching={false}
        onToggleIncrementalSummary={vi.fn()}
        detailLevel="exhaustive"
        detailPresets={[
          { code: "exhaustive", label: "篇幅：深度全量（适合 1~3 小时需求澄清长会）" },
        ]}
        onChangeDetailLevel={vi.fn()}
        onRunSummary={onRunSummary}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /生成完整纪要/ }));

    expect(await screen.findByText("确认生成完整会议纪要？")).toBeInTheDocument();
    expect(screen.getByText("企业级/项目级重点盯控优化")).toBeInTheDocument();
    expect(screen.getByText("共 643 条发言")).toBeInTheDocument();
    expect(
      screen.getByText("将基于当前会议全部逐字稿按章节流式生成完整纪要，长会议耗时较长并会消耗较多大模型 Token。"),
    ).toBeInTheDocument();
    expect(onRunSummary).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
    await waitFor(() => {
      expect(screen.queryByText("确认生成完整会议纪要？")).not.toBeInTheDocument();
    });
    expect(onRunSummary).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /生成完整纪要/ }));
    const confirmBtn = await screen.findByRole("button", { name: /确认生成/ });
    fireEvent.click(confirmBtn);

    expect(onRunSummary).toHaveBeenCalledTimes(1);
    expect(onRunSummary).toHaveBeenCalledWith(false);
  });

  it("shows overwrite warning when a final summary already exists", async () => {
    const onRunSummary = vi.fn();

    render(
      <SummaryHeaderControls
        hasMeeting={true}
        meetingTitle="周四上线复盘"
        turnCount={120}
        hasExistingFinal={true}
        isSummarizing={false}
        enableIncrementalSummary={true}
        incrementalSwitching={false}
        onToggleIncrementalSummary={vi.fn()}
        detailLevel="detailed"
        detailPresets={[{ code: "detailed", label: "篇幅：详尽细节（推荐）" }]}
        onChangeDetailLevel={vi.fn()}
        onRunSummary={onRunSummary}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /生成完整纪要/ }));

    expect(
      await screen.findByText("当前会议已存在「完整会议纪要」，重新生成将覆盖现有完整纪要内容且不可撤销。"),
    ).toBeInTheDocument();

    const overwriteBtn = screen.getByRole("button", { name: /确认覆盖并重新生成/ });
    fireEvent.click(overwriteBtn);

    expect(onRunSummary).toHaveBeenCalledTimes(1);
    expect(onRunSummary).toHaveBeenCalledWith(false);
  });
});
