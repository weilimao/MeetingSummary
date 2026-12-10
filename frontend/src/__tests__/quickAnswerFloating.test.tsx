import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QuickAnswerFloatingView } from "../components/quickAnswer/QuickAnswerFloatingView";
import { QuickAnswerPanel } from "../components/quickAnswer/QuickAnswerPanel";
import type { DesktopWindowBridge } from "../desktop/desktopWindowBridge";
import { useFloatingMode } from "../hooks/useFloatingMode";
import type { QuickAnswerCardItem } from "../hooks/useQuickAnswer";
import type { QuickAnswerTranscriptPayload } from "../types/events";

function makeCard(id: string, question: string, answer: string): QuickAnswerCardItem {
  return {
    id,
    question,
    answer,
    loading: false,
    createdAt: "2026-12-10T15:00:00",
    usedMeetingContext: false,
    roleLabel: "",
  };
}

function makeTranscript(id: string, text: string): QuickAnswerTranscriptPayload {
  return {
    utterance_id: id,
    text,
    start_ms: 1000,
    end_ms: 2500,
    duration_ms: 1500,
    created_at: "2026-12-10T15:00:00",
  };
}

describe("QuickAnswer floating mode UI and hook", () => {
  afterEach(() => {
    cleanup();
    sessionStorage.clear();
    vi.restoreAllMocks();
    window.history.replaceState(null, "", "/");
  });

  it("renders capture exclusion tag, newest-first cards, and triggers callbacks", () => {
    const onExitFloating = vi.fn();
    const onToggleListening = vi.fn();
    const onAskQuickAnswer = vi.fn();

    render(
      <QuickAnswerFloatingView
        listening={false}
        switchingListen={false}
        remoteRms={0}
        threshold={0.002}
        error=""
        onDismissError={vi.fn()}
        autoAnswer
        onToggleAutoAnswer={vi.fn()}
        responseStyle="concise"
        onChangeResponseStyle={vi.fn()}
        transcripts={[makeTranscript("u2", "第二个问题"), makeTranscript("u1", "第一个问题")]}
        qaCards={[
          makeCard("c2", "最新提问", "最新回答内容"),
          makeCard("c1", "较早提问", "较早回答内容"),
        ]}
        captureExcluded
        captureSupported
        exiting={false}
        onToggleListening={onToggleListening}
        onAskQuickAnswer={onAskQuickAnswer}
        onRetryQuickAnswer={vi.fn()}
        onRemoveCard={vi.fn()}
        onExitFloating={onExitFloating}
        onNotifySuccess={vi.fn()}
      />,
    );

    expect(screen.getByText("共享屏幕不可见")).toBeInTheDocument();

    const newestQuestion = screen.getByText("最新提问");
    const olderQuestion = screen.getByText("较早提问");
    expect(
      Boolean(newestQuestion.compareDocumentPosition(olderQuestion) & Node.DOCUMENT_POSITION_FOLLOWING),
    ).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: /退出浮窗/ }));
    expect(onExitFloating).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: /开启远程监听/ }));
    expect(onToggleListening).toHaveBeenCalledTimes(1);

    const input = screen.getByPlaceholderText("输入或粘贴对方问题，回车发送给 AI...");
    fireEvent.change(input, { target: { value: "请总结一下报价方案" } });
    fireEvent.keyDown(input, { key: "Enter", code: "Enter", charCode: 13 });
    expect(onAskQuickAnswer).toHaveBeenCalledWith("请总结一下报价方案");
  });

  it("renders warning tag when capture exclusion is inactive", () => {
    render(
      <QuickAnswerFloatingView
        listening
        switchingListen={false}
        remoteRms={0.01}
        threshold={0.002}
        error=""
        onDismissError={vi.fn()}
        autoAnswer
        onToggleAutoAnswer={vi.fn()}
        responseStyle="detailed"
        onChangeResponseStyle={vi.fn()}
        transcripts={[]}
        qaCards={[]}
        captureExcluded={false}
        captureSupported={false}
        exiting={false}
        onToggleListening={vi.fn()}
        onAskQuickAnswer={vi.fn()}
        onRetryQuickAnswer={vi.fn()}
        onRemoveCard={vi.fn()}
        onExitFloating={vi.fn()}
        onNotifySuccess={vi.fn()}
      />,
    );

    expect(screen.getByText("共享隐藏未生效")).toBeInTheDocument();
  });

  it("disables floating button when bridge is unavailable and triggers onEnterFloating when available", () => {
    const onEnterFloating = vi.fn();
    const baseProps = {
      listening: false,
      switchingListen: false,
      mode: null,
      remoteRms: 0,
      threshold: 0.002,
      error: "",
      onDismissError: vi.fn(),
      autoAnswer: true,
      onToggleAutoAnswer: vi.fn(),
      hasMeeting: false,
      meetingTitle: "",
      hasFinalSummary: false,
      hasIncrementalSummary: false,
      includeMeetingContext: false,
      onToggleIncludeContext: vi.fn(),
      contextSourceKind: "turns" as const,
      onChangeContextSourceKind: vi.fn(),
      responseStyle: "concise" as const,
      onChangeResponseStyle: vi.fn(),
      roleName: "",
      rolePrompt: "",
      onSaveRole: vi.fn().mockResolvedValue(undefined),
      transcripts: [],
      qaCards: [],
      onToggleListening: vi.fn(),
      onAskQuickAnswer: vi.fn(),
      onRetryQuickAnswer: vi.fn(),
      onRemoveCard: vi.fn(),
      onClearAll: vi.fn(),
      onNotifySuccess: vi.fn(),
    };

    const { rerender } = render(
      <QuickAnswerPanel {...baseProps} floatingAvailable={false} onEnterFloating={onEnterFloating} />,
    );
    const disabledBtn = screen.getByRole("button", { name: "切换为快捷浮窗模式" });
    expect(disabledBtn).toBeDisabled();

    rerender(
      <QuickAnswerPanel {...baseProps} floatingAvailable onEnterFloating={onEnterFloating} />,
    );
    const enabledBtn = screen.getByRole("button", { name: "切换为快捷浮窗模式" });
    expect(enabledBtn).toBeEnabled();
    fireEvent.click(enabledBtn);
    expect(onEnterFloating).toHaveBeenCalledTimes(1);
  });

  it("syncs floating state on mount and toggles via enterFloating/exitFloating", async () => {
    const bridge: DesktopWindowBridge = {
      available: true,
      getState: vi.fn().mockResolvedValue({
        mode: "floating",
        capture_excluded: true,
        capture_supported: true,
      }),
      setMode: vi.fn(async (mode) => ({
        mode,
        capture_excluded: mode === "floating",
        capture_supported: true,
      })),
    };

    const { result } = renderHook(() => useFloatingMode(bridge));

    await waitFor(() => {
      expect(result.current.floating).toBe(true);
      expect(result.current.captureExcluded).toBe(true);
      expect(result.current.captureSupported).toBe(true);
    });

    await act(async () => {
      await result.current.exitFloating();
    });
    expect(result.current.floating).toBe(false);
    expect(result.current.captureExcluded).toBe(false);

    await act(async () => {
      await result.current.enterFloating();
    });
    expect(result.current.floating).toBe(true);
    expect(result.current.captureExcluded).toBe(true);
  });
});
