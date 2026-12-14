import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { VirtualSearchSelect } from "../components/common/VirtualSearchSelect";
import { HardwareAsrCard } from "../components/settings/HardwareAsrCard";
import { LlmSettingsCard } from "../components/settings/LlmSettingsCard";
import { VOICEPRINT_READING_SCRIPTS, VoiceprintCard } from "../components/settings/VoiceprintCard";
import type { AppConfigPayload, RegisteredVoiceprint } from "../types/config";

describe("Settings layout cards", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  describe("VoiceprintCard", () => {
    it("renders three sections, reading script prompt, and compact empty state", () => {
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
      expect(screen.getByText("声纹库匹配灵敏度")).toBeInTheDocument();
      expect(screen.getByText("录入新声纹")).toBeInTheDocument();
      expect(screen.getByText(VOICEPRINT_READING_SCRIPTS[0])).toBeInTheDocument();
      expect(screen.getByText("已注册声纹")).toBeInTheDocument();
      expect(screen.getByText("（0）")).toBeInTheDocument();
      expect(screen.getByText("暂无已注册声纹")).toBeInTheDocument();

      fireEvent.click(screen.getByRole("button", { name: /换一句/ }));
      expect(screen.getByText(VOICEPRINT_READING_SCRIPTS[1])).toBeInTheDocument();
    });

    it("shows legacy high registry threshold warning and switches to 0.55 on click", async () => {
      const onUpdateSpeakerSettings = vi.fn().mockResolvedValue(undefined);
      const legacyConfig = {
        speaker: {
          enabled: true,
          local_multi_speaker: true,
          cluster_match_threshold: 0.54,
          enable_speaker_split: true,
          sherpa_num_threads: 1,
          max_embedding_duration_ms: 3500,
          local_user_name: "我",
          local_user_role: "本地参会人",
          registry_match_threshold: 0.72,
        },
      } as unknown as AppConfigPayload;

      render(
        <VoiceprintCard
          config={legacyConfig}
          voiceprints={[]}
          onUpdateSpeakerSettings={onUpdateSpeakerSettings}
          onEnrollVoiceprint={vi.fn()}
          onDeleteVoiceprint={vi.fn().mockResolvedValue(undefined)}
        />,
      );

      expect(screen.getByText(/当前声纹库匹配阈值为 0.72/)).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /切至推荐 0.55/ }));

      await waitFor(() => {
        expect(onUpdateSpeakerSettings).toHaveBeenCalledWith({
          local_multi_speaker: true,
          enable_speaker_split: true,
          cluster_match_threshold: 0.54,
          registry_match_threshold: 0.55,
        });
      });
    });

    it("shows registered voiceprints count, tags, sample badge, and deletes by speaker_id", async () => {
      const voiceprints: RegisteredVoiceprint[] = [
        { speaker_id: "spk_001", display_name: "张三", role: "架构师", sample_count: 2 },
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
      expect(screen.getByText("张三 (架构师) · 2样本")).toBeInTheDocument();
      expect(screen.getByText("李四 (产品)")).toBeInTheDocument();

      const closeIcons = container.querySelectorAll(".ant-tag-close-icon");
      expect(closeIcons.length).toBe(2);
      fireEvent.click(closeIcons[0]);

      await waitFor(() => {
        expect(onDeleteVoiceprint).toHaveBeenCalledWith("spk_001");
      });
    });

    it("shows validation hint when enrolling or importing with empty name, and triggers audio import", async () => {
      const onEnrollVoiceprint = vi.fn();
      const onImportVoiceprint = vi.fn().mockResolvedValue({
        ok: true,
        voiceprint: { speaker_id: "vp_1", display_name: "大哥", role: "研发", sample_count: 1 },
        voiced_ms: 3200,
      });

      const { container } = render(
        <VoiceprintCard
          config={null}
          voiceprints={[]}
          onUpdateSpeakerSettings={vi.fn().mockResolvedValue(undefined)}
          onEnrollVoiceprint={onEnrollVoiceprint}
          onImportVoiceprint={onImportVoiceprint}
          onDeleteVoiceprint={vi.fn().mockResolvedValue(undefined)}
        />,
      );

      fireEvent.click(screen.getByRole("button", { name: /录制 4 秒声纹入库/ }));
      expect(await screen.findByText("请先输入姓名再录制声纹。")).toBeInTheDocument();
      expect(onEnrollVoiceprint).not.toHaveBeenCalled();

      fireEvent.click(screen.getByRole("button", { name: /导入音频识别声纹/ }));
      expect(await screen.findByText("请先输入姓名再导入音频识别声纹。")).toBeInTheDocument();
      expect(onImportVoiceprint).not.toHaveBeenCalled();

      fireEvent.change(screen.getByPlaceholderText("姓名（如：张三）"), { target: { value: "大哥" } });
      fireEvent.change(screen.getByPlaceholderText("角色（如：技术负责人）"), { target: { value: "研发" } });

      const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
      const sampleFile = new File([new Uint8Array(64)], "boss.wav", { type: "audio/wav" });
      fireEvent.change(fileInput, { target: { files: [sampleFile] } });

      await waitFor(() => {
        expect(onImportVoiceprint).toHaveBeenCalledWith("大哥", "研发", sampleFile);
      });
      expect(await screen.findByText(/导入成功：大哥 \(研发\)，有效人声 3\.2 秒/)).toBeInTheDocument();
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

  describe("LlmSettingsCard incremental trigger settings", () => {
    it("displays default 12 turns / 90s and saves updated incremental trigger settings", async () => {
      const onSaveIncrementalSettings = vi.fn().mockResolvedValue(undefined);
      const mockCfg = {
        llm: {
          active_profile: "openai_default",
          summary_interval_seconds: 90,
          summary_min_new_turns: 12,
          summary_detail_level: "detailed",
          detail_level_presets: [],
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
      } as unknown as AppConfigPayload;

      render(
        <LlmSettingsCard
          config={mockCfg}
          summaryDetailLevel="detailed"
          onSaveLlm={vi.fn().mockResolvedValue(undefined)}
          onSaveIncrementalSettings={onSaveIncrementalSettings}
          onTestLlm={vi.fn()}
          onRevealLlmKey={vi.fn()}
        />,
      );

      expect(screen.getByText("实时增量纪要触发策略")).toBeInTheDocument();
      const minTurnsInput = screen.getByRole("spinbutton", { name: "最低新增发言条数" });
      const intervalInput = screen.getByRole("spinbutton", { name: "最小触发间隔" });
      expect(minTurnsInput).toHaveValue("12");
      expect(intervalInput).toHaveValue("90");

      fireEvent.change(minTurnsInput, { target: { value: "20" } });
      fireEvent.change(intervalInput, { target: { value: "150" } });
      fireEvent.click(screen.getByRole("button", { name: /保存触发策略/ }));

      await waitFor(() => {
        expect(onSaveIncrementalSettings).toHaveBeenCalledWith({
          summary_interval_seconds: 150,
          summary_min_new_turns: 20,
        });
      });
      expect(
        await screen.findByText("已生效：满 20 条且间隔 150 秒时自动生成增量纪要"),
      ).toBeInTheDocument();
    });

    it("swaps model and key positions, fetches models, and selects from virtual searchable dropdown", async () => {
      const onSaveLlm = vi.fn().mockResolvedValue(undefined);
      const onFetchModels = vi.fn().mockResolvedValue({
        ok: true,
        provider: "openai",
        models: [
          "gpt-4o-mini",
          "workbuddy/deepseek-v4.1-flash",
          "claude-3-7-sonnet",
          ...Array.from({ length: 500 }, (_, i) => `extra-model-${i}`),
        ],
        count: 503,
      });

      const mockCfg = {
        llm: {
          active_profile: "openai_default",
          summary_interval_seconds: 90,
          summary_min_new_turns: 12,
          summary_detail_level: "detailed",
          detail_level_presets: [],
          profiles: {
            openai_default: {
              provider: "openai",
              base_url: "http://127.0.0.1:18444/route",
              model: "gpt-4o-mini",
              temperature: 0.2,
              max_tokens: 4096,
              has_api_key: true,
              api_key_masked: "sk-1...abcd",
            },
          },
        },
      } as unknown as AppConfigPayload;

      const { container } = render(
        <LlmSettingsCard
          config={mockCfg}
          summaryDetailLevel="detailed"
          onSaveLlm={onSaveLlm}
          onTestLlm={vi.fn()}
          onFetchModels={onFetchModels}
          onRevealLlmKey={vi.fn()}
        />,
      );

      // Verify Base URL -> API Key -> 模型名称 -> 单次最大输出 order in grid
      const labels = Array.from(container.querySelectorAll(".settings-form-grid .field-label")).map(
        (el) => el.textContent?.trim(),
      );
      expect(labels).toEqual([
        "配置档位",
        "协议类型",
        "Base URL",
        "API Key",
        "模型名称",
        "单次最大输出（Max Tokens）",
      ]);

      // Enter a new key and fetch models
      const keyInput = screen.getByPlaceholderText("已配置 (sk-1...abcd)");
      fireEvent.change(keyInput, { target: { value: "sk-fresh-key" } });
      fireEvent.click(screen.getByRole("button", { name: /获取模型/ }));

      await waitFor(() => {
        expect(onFetchModels).toHaveBeenCalledWith({
          profile_name: "openai_default",
          provider: "openai",
          base_url: "http://127.0.0.1:18444/route",
          api_key: "sk-fresh-key",
        });
      });

      expect(await screen.findByText(/已获取 503 个可用模型/)).toBeInTheDocument();

      // Open dropdown and verify virtual list limits rendered option nodes
      const modelInput = screen.getByRole("combobox", { name: "模型名称" });
      fireEvent.focus(modelInput);
      const renderedOptions = container.querySelectorAll('[role="option"]');
      expect(renderedOptions.length).toBeGreaterThan(0);
      expect(renderedOptions.length).toBeLessThan(30);

      // Search filter and select
      fireEvent.change(modelInput, { target: { value: "deepseek" } });
      const targetOption = await screen.findByRole("option", {
        name: "workbuddy/deepseek-v4.1-flash",
      });
      fireEvent.click(targetOption);

      expect((modelInput as HTMLInputElement).value).toBe("workbuddy/deepseek-v4.1-flash");

      // Save and verify selected model is submitted
      fireEvent.click(screen.getByRole("button", { name: /保存并启用/ }));
      await waitFor(() => {
        expect(onSaveLlm).toHaveBeenCalledWith(
          expect.objectContaining({
            profile_name: "openai_default",
            base_url: "http://127.0.0.1:18444/route",
            api_key: "sk-fresh-key",
            model: "workbuddy/deepseek-v4.1-flash",
          }),
        );
      });
    });
  });

  describe("VirtualSearchSelect", () => {
    it("virtualizes 2000 options on scroll and supports direct custom text input", () => {
      const manyModels = Array.from({ length: 2000 }, (_, i) => `provider/model-${i}`);
      const handleChange = vi.fn();

      const { container, rerender } = render(
        <VirtualSearchSelect
          value="provider/model-0"
          onChange={handleChange}
          options={manyModels}
          ariaLabel="模型选择器"
        />,
      );

      const input = screen.getByRole("combobox", { name: "模型选择器" });
      fireEvent.focus(input);

      // Only viewport + overscan slice should be mounted in the DOM
      const initialOptions = container.querySelectorAll('[role="option"]');
      expect(initialOptions.length).toBeGreaterThan(5);
      expect(initialOptions.length).toBeLessThan(25);
      expect(initialOptions[0].getAttribute("data-virtual-index")).toBe("0");

      // Simulate scrolling down to ~1800px (index ~50)
      const listbox = screen.getByRole("listbox");
      fireEvent.scroll(listbox, { target: { scrollTop: 1800 } });

      const scrolledOptions = container.querySelectorAll('[role="option"]');
      const firstVisibleIndex = Number(scrolledOptions[0].getAttribute("data-virtual-index"));
      expect(firstVisibleIndex).toBeGreaterThan(35);
      expect(scrolledOptions.length).toBeLessThan(25);

      // Custom typing outside option list updates value immediately
      fireEvent.change(input, { target: { value: "custom/my-finetuned-llm" } });
      expect(handleChange).toHaveBeenCalledWith("custom/my-finetuned-llm");

      rerender(
        <VirtualSearchSelect
          value="custom/my-finetuned-llm"
          onChange={handleChange}
          options={manyModels}
          ariaLabel="模型选择器"
        />,
      );
      expect(screen.getByText(/使用自定义模型：custom\/my-finetuned-llm/)).toBeInTheDocument();
    });
  });
});
