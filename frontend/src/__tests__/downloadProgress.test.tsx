import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TopControlBar } from "../components/layout/TopControlBar";
import { HardwareAsrCard } from "../components/settings/HardwareAsrCard";
import { ModelDownloadProgress } from "../components/settings/ModelDownloadProgress";
import type { DownloadProgressInfo } from "../types/config";
import { formatBytes, formatEta, formatSpeed } from "../utils/format";

describe("Model download progress UI and formatters", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("formats bytes, speed, and ETA accurately", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1024 * 1024 * 128.4)).toBe("128.4 MB");
    expect(formatBytes(1024 * 1024 * 1024 * 1.5)).toBe("1.50 GB");
    expect(formatSpeed(1024 * 1024 * 12.5)).toBe("12.5 MB/s");
    expect(formatEta(45)).toBe("剩余 45 秒");
    expect(formatEta(125)).toBe("剩余 2 分 5 秒");
  });

  it("renders determinate ONNX progress with percentage, size, speed, ETA, and step badge", () => {
    const progress: DownloadProgressInfo = {
      active: true,
      phase: "downloading",
      stage_message: "正在下载 [1/3] SenseVoice 离线语音识别模型",
      current_file: "SenseVoice 离线语音识别模型",
      completed_items: 0,
      total_items: 3,
      downloaded_bytes: 128 * 1024 * 1024,
      total_bytes: 256 * 1024 * 1024,
      percent: 50.0,
      speed_bps: 16 * 1024 * 1024,
      eta_seconds: 8,
    };

    render(<ModelDownloadProgress downloading={true} progress={progress} />);

    expect(screen.getByText("正在下载 [1/3] SenseVoice 离线语音识别模型")).toBeInTheDocument();
    expect(screen.getByText("1/3")).toBeInTheDocument();
    expect(screen.getByText(/50\.0% · 128\.0 MB \/ 256\.0 MB · 16\.0 MB\/s · 剩余 8 秒/)).toBeInTheDocument();
  });

  it("renders indeterminate GPU cache download progress with downloaded bytes and speed", () => {
    const progress: DownloadProgressInfo = {
      active: true,
      phase: "downloading",
      stage_message: "正在后台下载语音识别与标点大模型 (paraformer-zh + ct-punc)...",
      current_file: "Paraformer-zh + ct-punc",
      completed_items: 0,
      total_items: 2,
      downloaded_bytes: 340 * 1024 * 1024,
      total_bytes: null,
      percent: null,
      speed_bps: 10 * 1024 * 1024,
      eta_seconds: null,
    };

    render(<ModelDownloadProgress downloading={true} progress={progress} />);

    expect(screen.getByText("1/2")).toBeInTheDocument();
    expect(screen.getByText(/已下载 340\.0 MB · 10\.0 MB\/s/)).toBeInTheDocument();
  });

  it("renders extracting phase cleanly", () => {
    const progress: DownloadProgressInfo = {
      active: true,
      phase: "extracting",
      stage_message: "正在解压 SenseVoice 离线语音识别模型...",
      current_file: "SenseVoice 离线语音识别模型",
      completed_items: 0,
      total_items: 3,
      downloaded_bytes: 256 * 1024 * 1024,
      total_bytes: 256 * 1024 * 1024,
      percent: 100.0,
      speed_bps: 0,
      eta_seconds: null,
    };

    render(<ModelDownloadProgress downloading={true} progress={progress} />);
    expect(screen.getByText("正在解压模型文件，请稍候...")).toBeInTheDocument();
  });

  it("integrates live download progress inside TopControlBar and HardwareAsrCard", () => {
    const progress: DownloadProgressInfo = {
      active: true,
      phase: "downloading",
      stage_message: "正在下载 [2/3] ERes2NetV2 本地声纹识别模型",
      current_file: "ERes2NetV2 本地声纹识别模型",
      completed_items: 1,
      total_items: 3,
      downloaded_bytes: 15 * 1024 * 1024,
      total_bytes: 30 * 1024 * 1024,
      percent: 50.0,
      speed_bps: 5 * 1024 * 1024,
      eta_seconds: 3,
    };

    render(
      <TopControlBar
        meetingTitle="测试会议"
        onMeetingTitleChange={vi.fn()}
        onCommitTitle={vi.fn()}
        isRunning={false}
        hasMeeting={false}
        onToggleListen={vi.fn()}
        runtimeMode="light_cpu"
        onSwitchRuntimeMode={vi.fn()}
        language="zh_en"
        languagePresets={[{ code: "zh_en", label: "中英混搭", mode: "mixed" }]}
        onChangeLanguage={vi.fn()}
        models={{ asr_ready: true, speaker_ready: false, vad_ready: true }}
        modelAlertOverride={progress.stage_message}
        modelDownloading={true}
        modelProgress={progress}
        onDownloadModels={vi.fn()}
        audioDevices={{ local_mic: "Mic", remote_loopback: "Speaker" }}
        meters={{ localRms: 0, remoteRms: 0, threshold: 0.002 }}
        enableMic={true}
        enableLoopback={true}
        micSwitching={false}
        loopbackSwitching={false}
        onToggleMic={vi.fn()}
        onToggleLoopback={vi.fn()}
        pipelineError=""
        onDismissPipelineError={vi.fn()}
        saveBanner={null}
        onDismissSaveBanner={vi.fn()}
        onEditSavedTitle={vi.fn()}
        onGoSummaryDetail={vi.fn()}
        onGoHistory={vi.fn()}
        onPreviewArchive={vi.fn()}
        onExportArchive={vi.fn()}
        isCompact={false}
      />,
    );

    expect(screen.getByTestId("model-download-progress")).toBeInTheDocument();
    expect(screen.getByText(/15\.0 MB \/ 30\.0 MB/)).toBeInTheDocument();

    cleanup();

    render(
      <HardwareAsrCard
        config={null}
        modelsStatusNote={progress.stage_message}
        modelDownloading={true}
        modelProgress={progress}
        onSwitchRuntimeMode={vi.fn().mockResolvedValue(undefined)}
        onUpdatePowerThreads={vi.fn().mockResolvedValue(undefined)}
        onDownloadModels={vi.fn().mockResolvedValue(undefined)}
        onSaveAsr={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByTestId("model-download-progress")).toBeInTheDocument();
    expect(screen.getByText(/5\.0 MB\/s · 剩余 3 秒/)).toBeInTheDocument();
  });
});
