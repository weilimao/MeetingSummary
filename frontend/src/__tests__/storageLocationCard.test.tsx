import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { StorageLocationCard } from "../components/settings/StorageLocationCard";
import type { AppConfigPayload } from "../types/config";

function makeConfig(overrides: Partial<AppConfigPayload["storage"]> = {}): AppConfigPayload {
  return {
    runtime_mode: "light_cpu",
    capabilities: {
      sherpa_onnx_installed: true,
      funasr_installed: false,
      torch_installed: false,
      cuda_available: false,
      gpu_name: null,
      gpu_large_ready: false,
      is_frozen: true,
    },
    models: { asr_ready: true, speaker_ready: true, vad_ready: true },
    asr: {
      provider: "sherpa_onnx",
      device: "cpu",
      language: "zh_en",
      language_presets: [{ code: "zh_en", label: "中英混搭", mode: "mixed" }],
      enable_speech_gate: true,
      silero_vad_threshold: 0.35,
      sherpa_num_threads: 1,
      funasr_model: "paraformer-zh",
      hotwords: "",
      openai_base_url: "",
      openai_model: "",
      has_openai_api_key: false,
    },
    llm: {
      active_profile: "openai_default",
      summary_interval_seconds: 90,
      summary_detail_level: "detailed",
      detail_level_presets: [{ code: "detailed", label: "详尽" }],
      profiles: {},
    },
    speaker: {
      enabled: true,
      local_multi_speaker: true,
      cluster_match_threshold: 0.54,
      enable_speaker_split: true,
      sherpa_num_threads: 1,
      max_embedding_duration_ms: 3500,
      local_user_name: "我",
      local_user_role: "本地参会人",
      registry_match_threshold: 0.58,
    },
    storage: {
      data_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary",
      default_data_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary",
      is_custom: false,
      db_path: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary\\data\\meetings.db",
      export_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary\\data\\exports",
      models_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary\\models",
      ...overrides,
    },
  };
}

describe("StorageLocationCard", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("browses directory and submits migration payload", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/config/storage/browse")) {
        return new Response(JSON.stringify({ cancelled: false, path: "D:\\MeetingData" }), {
          status: 200,
        });
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const onUpdateStorageLocation = vi.fn(async (payload) => ({
      ok: true,
      data_dir: payload.data_dir,
      default_data_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary",
      is_custom: true,
      migrated_existing: payload.migrate_existing,
      copied_files: 6,
      copied_bytes: 2621440,
      source_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary",
    }));
    const onStorageChanged = vi.fn();

    render(
      <StorageLocationCard
        config={makeConfig()}
        onUpdateStorageLocation={onUpdateStorageLocation}
        onStorageChanged={onStorageChanged}
      />,
    );

    expect(screen.getByText("默认位置")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /选择文件夹/ }));
    await waitFor(() => {
      expect(screen.getByDisplayValue("D:\\MeetingData")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /应用并迁移数据/ }));
    await waitFor(() => {
      expect(onUpdateStorageLocation).toHaveBeenCalledWith({
        data_dir: "D:\\MeetingData",
        migrate_existing: true,
        reset_to_default: false,
      });
    });

    expect(onStorageChanged).toHaveBeenCalledTimes(1);
    expect(await screen.findByText(/已切换数据目录至 D:\\MeetingData，并迁移 6 个文件/)).toBeInTheDocument();
  });
});
