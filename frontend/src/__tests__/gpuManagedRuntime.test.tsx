import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { HardwareAsrCard } from "../components/settings/HardwareAsrCard";

function createFrozenConfig(overrides: {
  runtimeMode?: "light_cpu" | "gpu_large";
  managedInstalled?: boolean;
  cudaAvailable?: boolean;
} = {}) {
  const managedInstalled = overrides.managedInstalled ?? false;
  const cudaAvailable = overrides.cudaAvailable ?? false;
  return {
    runtime_mode: overrides.runtimeMode ?? "light_cpu",
    capabilities: {
      platform: "win32",
      cuda_supported: true,
      sherpa_onnx_installed: true,
      funasr_installed: managedInstalled,
      modelscope_installed: managedInstalled,
      torch_installed: managedInstalled,
      cuda_available: cudaAvailable,
      gpu_name: cudaAvailable ? "NVIDIA GeForce RTX 5070 Laptop GPU" : null,
      nvidia_gpu_detected: true,
      hardware_gpu_name: "NVIDIA GeForce RTX 5070 Laptop GPU",
      gpu_large_ready: managedInstalled && cudaAvailable,
      gpu_runtime_mode: managedInstalled ? "managed_runtime" : "none",
      gpu_runtime_installed: managedInstalled,
      gpu_runtime_dir: "D:\\TXHYGpuRuntime",
      is_frozen: true,
    },
    models: { asr_ready: true, speaker_ready: true, vad_ready: true },
    gpu_models: {
      asr_ready: managedInstalled,
      punc_ready: managedInstalled,
      speaker_ready: managedInstalled,
      all_ready: managedInstalled,
      cache_dir: "D:\\TXHYGpuRuntime\\modelscope_cache",
      downloading: false,
      last_error: null,
      stage_message: "",
    },
    gpu_setup: {
      python_exe: "C:\\Program Files\\TXHY\\backend\\txhy-server.exe",
      project_root: "C:\\Program Files\\TXHY",
      commands_cn: [],
      commands_official: [],
    },
    asr: {
      provider: "sherpa_onnx",
      device: "cpu",
      language: "zh_en",
      language_presets: [{ code: "zh_en", label: "中英混搭（推荐）", mode: "mixed" }],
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
      enable_incremental_summary: true,
      summary_interval_seconds: 90,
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
      registry_match_threshold: 0.55,
    },
    audio: { enable_mic: true, enable_loopback: true },
  };
}

describe("Managed desktop GPU runtime UI", () => {
  let mockConfig: ReturnType<typeof createFrozenConfig>;
  let runtimeStatus: Record<string, unknown>;
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mockConfig = createFrozenConfig();
    runtimeStatus = {
      installed: false,
      runtime_dir: "D:\\TXHYGpuRuntime",
      default_runtime_dir: "C:\\Users\\demo\\AppData\\Roaming\\TXHYMeetingSummary\\gpu_runtime",
      is_custom_dir: true,
      python_exe: "D:\\TXHYGpuRuntime\\python\\python.exe",
      modelscope_cache_dir: "D:\\TXHYGpuRuntime\\modelscope_cache",
      torch_installed: false,
      funasr_installed: false,
      modelscope_installed: false,
      cuda_available: false,
      kernel_ok: false,
      gpu_name: null,
      torch_version: "",
      cuda_version: "",
      compute_capability: "",
      python_version: "",
      worker_version: "",
      mirror: "",
      installed_at: "",
      warning_message: "",
      installing: false,
      last_error: null,
      stage_message: "",
      free_bytes: 50 * 1024 * 1024 * 1024,
      min_required_bytes: 8 * 1024 * 1024 * 1024,
      path_warnings: [],
      progress: null,
      log_tail: [],
      worker_running: false,
      cuda_supported: true,
    };

    Object.defineProperty(window, "innerWidth", { writable: true, configurable: true, value: 1440 });
    vi.stubGlobal(
      "WebSocket",
      class {
        onmessage = null;
        onclose = null;
        close() {}
      },
    );
    fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method || "GET";
      if (url.includes("/api/config/gpu/runtime/install") && method === "POST") {
        runtimeStatus = {
          ...runtimeStatus,
          installing: true,
          stage_message: "正在安装 PyTorch CUDA 12.8...",
          progress: {
            active: true,
            phase: "downloading",
            stage_message: "正在安装 PyTorch CUDA 12.8...",
            current_file: "PyTorch CUDA 12.8",
            completed_items: 1,
            total_items: 5,
            downloaded_bytes: 200 * 1024 * 1024,
            total_bytes: null,
            percent: null,
            speed_bps: 12 * 1024 * 1024,
            eta_seconds: null,
          },
        };
        return new Response(
          JSON.stringify({
            started: true,
            installing: true,
            runtime_dir: "D:\\TXHYGpuRuntime",
            message: "已开始后台下载并安装独立 GPU 运行模块。",
            progress: runtimeStatus.progress,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config/gpu/runtime/status")) {
        return new Response(JSON.stringify(runtimeStatus), { status: 200 });
      }
      if (url.includes("/api/config/gpu/runtime") && method === "DELETE") {
        mockConfig = createFrozenConfig({ managedInstalled: false, cudaAvailable: false });
        runtimeStatus = { ...runtimeStatus, installed: false, installing: false };
        return new Response(
          JSON.stringify({ ok: true, removed: true, runtime_dir: "D:\\TXHYGpuRuntime", switched_to_cpu: true }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config/runtime-mode") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        mockConfig.runtime_mode = body.mode;
        return new Response(JSON.stringify({ ok: true, runtime_mode: body.mode }), { status: 200 });
      }
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/mcp")) {
        return new Response(JSON.stringify({ enabled: true, http_url: "http://127.0.0.1:8765/mcp" }), {
          status: 200,
        });
      }
      if (url.includes("/api/config")) {
        return new Response(JSON.stringify(mockConfig), { status: 200 });
      }
      if (url.includes("/api/meetings/active")) {
        return new Response(JSON.stringify({ active: null, speakers: [], audio_devices: {} }), { status: 200 });
      }
      if (url.includes("/api/meetings")) {
        return new Response(JSON.stringify({ meetings: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("shows in-app managed GPU module installer in frozen desktop mode and starts install", async () => {
    render(<App />);
    await waitFor(() => {
      expect(screen.getByText("独显大模型 (GPU)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("独显大模型 (GPU)"));

    expect(await screen.findByTestId("gpu-managed-runtime-panel")).toBeInTheDocument();
    expect(screen.getByText(/桌面端按需安装：点击下方按钮即可下载安装独立 GPU 运行模块/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /立即启用独显模式/ })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /一键安装独显模块/ }));

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u, init]) =>
          String(u).includes("/api/config/gpu/runtime/install") && init?.method === "POST",
        ),
      ).toBe(true);
    });
    expect(await screen.findByRole("button", { name: /取消安装/ })).toBeInTheDocument();
    expect(screen.getByTestId("model-download-progress")).toBeInTheDocument();
  }, 15000);

  it("does not show misleading switched feedback when mode switch is intercepted", async () => {
    render(
      <HardwareAsrCard
        config={createFrozenConfig() as never}
        modelsStatusNote=""
        modelDownloading={false}
        onSwitchRuntimeMode={vi.fn().mockResolvedValue(false)}
        onUpdatePowerThreads={vi.fn().mockResolvedValue(undefined)}
        onDownloadModels={vi.fn().mockResolvedValue(undefined)}
        onSaveAsr={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    fireEvent.click(screen.getByText("独立显卡大模型模式 (GPU)"));

    expect(
      await screen.findByText("尚未安装独显模块，请先在安装向导中完成安装后再切换。"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/已切换为：独立显卡大模型模式/)).not.toBeInTheDocument();
  });
});
