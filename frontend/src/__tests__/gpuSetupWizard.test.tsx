import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

function createConfig(overrides: {
  runtimeMode?: "light_cpu" | "gpu_large";
  funasrInstalled?: boolean;
  cudaAvailable?: boolean;
  gpuModelsReady?: boolean;
} = {}) {
  const funasrInstalled = overrides.funasrInstalled ?? false;
  const cudaAvailable = overrides.cudaAvailable ?? false;
  const gpuModelsReady = overrides.gpuModelsReady ?? false;
  return {
    runtime_mode: overrides.runtimeMode ?? "light_cpu",
    capabilities: {
      sherpa_onnx_installed: true,
      funasr_installed: funasrInstalled,
      modelscope_installed: funasrInstalled,
      torch_installed: cudaAvailable,
      cuda_available: cudaAvailable,
      gpu_name: cudaAvailable ? "NVIDIA GeForce RTX 4070" : null,
      nvidia_gpu_detected: true,
      hardware_gpu_name: "NVIDIA GeForce RTX 4070",
      gpu_large_ready: funasrInstalled && cudaAvailable,
    },
    models: { asr_ready: true, speaker_ready: true, vad_ready: true },
    gpu_models: {
      asr_ready: gpuModelsReady,
      punc_ready: gpuModelsReady,
      speaker_ready: gpuModelsReady,
      all_ready: gpuModelsReady,
      cache_dir: "C:\\Users\\demo\\.cache\\modelscope",
      downloading: false,
      last_error: null,
      stage_message: "",
    },
    gpu_setup: {
      python_exe: "C:\\Users\\demo\\.conda\\envs\\txhy-summary\\python.exe",
      project_root: "E:\\GPT\\TXHYMeetingSummary",
      commands_cn: [
        "pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128",
        'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0" -i https://pypi.tuna.tsinghua.edu.cn/simple',
      ],
      commands_official: [
        "pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128",
        'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0"',
      ],
    },
    asr: {
      provider: "sherpa_onnx",
      device: "cpu",
      language: "zh_en",
      language_presets: [{ code: "zh_en", label: "中英混搭（推荐）", mode: "mixed" }],
      enable_speech_gate: true,
      silero_vad_threshold: 0.5,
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
      summary_interval_seconds: 60,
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
      registry_match_threshold: 0.65,
    },
    audio: { enable_mic: true, enable_loopback: true },
  };
}

describe("GPU setup wizard and standalone GPU model download UI", () => {
  let mockConfig: ReturnType<typeof createConfig>;
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mockConfig = createConfig();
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
      if (url.includes("/api/config/voiceprints")) {
        return new Response(JSON.stringify({ voiceprints: [] }), { status: 200 });
      }
      if (url.includes("/api/config/mcp")) {
        return new Response(JSON.stringify({ enabled: true, http_url: "http://127.0.0.1:8765/mcp" }), {
          status: 200,
        });
      }
      if (url.includes("/api/config/runtime-mode") && method === "PUT") {
        const body = JSON.parse(String(init?.body || "{}"));
        mockConfig.runtime_mode = body.mode;
        return new Response(JSON.stringify({ ok: true, runtime_mode: body.mode }), { status: 200 });
      }
      if (url.includes("/api/config/gpu/models/download") && method === "POST") {
        return new Response(
          JSON.stringify({ started: true, downloading: true, message: "已开始后台下载独显大模型权重" }),
          { status: 200 },
        );
      }
      if (url.includes("/api/config/gpu/models/status")) {
        return new Response(
          JSON.stringify({
            ...mockConfig.gpu_models,
            all_ready: true,
            asr_ready: true,
            punc_ready: true,
            speaker_ready: true,
            downloading: false,
            last_error: null,
            stage_message: "独显大模型权重已全部下载并缓存就绪。",
          }),
          { status: 200 },
        );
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
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("opens GpuSetupModal when clicking GPU mode without dependencies and triggers script download", async () => {
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("独显大模型 (GPU)")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText("独显大模型 (GPU)"));

    expect(await screen.findByText("独显大模型 (GPU) 一键安装与下载向导")).toBeInTheDocument();
    expect(screen.queryByText(/为什么不能/)).not.toBeInTheDocument();
    expect(screen.getByText(/安装教程：按下方 3 步操作即可启用独显大模型模式/)).toBeInTheDocument();
    expect(screen.getByText(/检测到显卡：NVIDIA GeForce RTX 4070/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /立即启用独显模式/ })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /下载一键安装脚本/ }));
    expect(clickSpy).toHaveBeenCalled();
  }, 15000);

  it("supports standalone UI GPU model download in TopControlBar and wizard when funasr is ready", async () => {
    mockConfig = createConfig({
      runtimeMode: "gpu_large",
      funasrInstalled: true,
      cudaAvailable: true,
      gpuModelsReady: false,
    });
    render(<App />);

    expect(await screen.findByText(/检测到独显大模型权重（Paraformer-zh \/ CAM\+\+）尚未缓存/)).toBeInTheDocument();
    const topDownloadBtn = screen.getByRole("button", { name: /一键下载独显模型/ });
    fireEvent.click(topDownloadBtn);

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([u]) => String(u).includes("/api/config/gpu/models/download")),
      ).toBe(true);
    });
  }, 15000);
});
