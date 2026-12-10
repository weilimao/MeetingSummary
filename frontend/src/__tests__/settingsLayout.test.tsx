import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HardwareAsrCard } from "../components/settings/HardwareAsrCard";
import { VoiceprintCard } from "../components/settings/VoiceprintCard";
import type { RegisteredVoiceprint } from "../types/config";

describe("Settings layout cards", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  describe("VoiceprintCard", () => {
    it("renders three sections and compact empty state when no voiceprints registered", () => {
      render(
        <VoiceprintCard
          config={null}
          voiceprints={[]}
          onUpdateSpeakerSettings={vi.fn().mockResolvedValue(undefined)}
          onEnrollVoiceprint={vi.fn()}
          onDeleteVoiceprint={vi.fn().mockResolvedValue(undefined)}
        />,
      );

      expect(screen.getByText("已注册团队声纹库与多人分离")).toBeInTheDocument();
      expect(screen.getByText("多人分离设置")).toBeInTheDocument();
      expect(screen.getByText("录入新声纹")).toBeInTheDocument();
      expect(screen.getByText("已注册声纹")).toBeInTheDocument();
      expect(screen.getByText("（0）")).toBeInTheDocument();
      expect(screen.getByText("暂无已注册声纹")).toBeInTheDocument();
    });

    it("shows registered voiceprints count, tags, and deletes by speaker_id", async () => {
      const voiceprints: RegisteredVoiceprint[] = [
        { speaker_id: "spk_001", display_name: "张三", role: "架构师", sample_count: 1 },
        { speaker_id: "spk_002", display_name: "李四", role: "产品", sample_count: 1 },
      ];
      const onDeleteVoiceprint = vi.fn().mockResolvedValue(undefined);

      const { container } = render(
        <VoiceprintCard
          config={null}
          voiceprints={voiceprints}
          onUpdateSpeakerSettings={vi.fn().mockResolvedValue(undefined)}
          onEnrollVoiceprint={vi.fn()}
          onDeleteVoiceprint={onDeleteVoiceprint}
        />,
      );

      expect(screen.getByText("（2）")).toBeInTheDocument();
      expect(screen.getByText("张三 (架构师)")).toBeInTheDocument();
      expect(screen.getByText("李四 (产品)")).toBeInTheDocument();

      const closeIcons = container.querySelectorAll(".ant-tag-close-icon");
      expect(closeIcons.length).toBe(2);
      fireEvent.click(closeIcons[0]);

      await waitFor(() => {
        expect(onDeleteVoiceprint).toHaveBeenCalledWith("spk_001");
      });
    });

    it("shows validation hint and skips API call when enrolling with empty name", async () => {
      const onEnrollVoiceprint = vi.fn();

      render(
        <VoiceprintCard
          config={null}
          voiceprints={[]}
          onUpdateSpeakerSettings={vi.fn().mockResolvedValue(undefined)}
          onEnrollVoiceprint={onEnrollVoiceprint}
          onDeleteVoiceprint={vi.fn().mockResolvedValue(undefined)}
        />,
      );

      fireEvent.click(screen.getByRole("button", { name: /录制 3 秒声纹入库/ }));

      expect(await screen.findByText("请先输入姓名再录制声纹。")).toBeInTheDocument();
      expect(onEnrollVoiceprint).not.toHaveBeenCalled();
    });
  });

  describe("HardwareAsrCard", () => {
    it("renders three sections with labeled ONNX download field and saves ASR defaults", async () => {
      const onSaveAsr = vi.fn().mockResolvedValue(undefined);

      render(
        <HardwareAsrCard
          config={null}
          modelsStatusNote=""
          modelDownloading={false}
          onSwitchRuntimeMode={vi.fn().mockResolvedValue(undefined)}
          onUpdatePowerThreads={vi.fn().mockResolvedValue(undefined)}
          onDownloadModels={vi.fn().mockResolvedValue(undefined)}
          onSaveAsr={onSaveAsr}
        />,
      );

      expect(screen.getByText("硬件运行模式、离线模型与语音转文字 (ASR)")).toBeInTheDocument();
      expect(screen.getByText("运行模式")).toBeInTheDocument();
      expect(screen.getByText("离线模型与功耗")).toBeInTheDocument();
      expect(screen.getByText("语音识别 (ASR)")).toBeInTheDocument();
      expect(screen.getByText("离线 ONNX 模型")).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: /保存 ASR 设置/ }));

      await waitFor(() => {
        expect(onSaveAsr).toHaveBeenCalledWith({
          provider: "sherpa_onnx",
          device: "cpu",
          language: "zh_en",
          enable_speech_gate: true,
          hotwords: "",
        });
      });
    });
  });
});
