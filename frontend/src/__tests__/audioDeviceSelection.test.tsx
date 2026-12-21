import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TopControlBar } from "../components/layout/TopControlBar";
import { AudioDeviceCard } from "../components/settings/AudioDeviceCard";
import type { AudioDevicesListResponse } from "../types/config";

afterEach(() => {
  cleanup();
});

const sampleDevicesInfo: AudioDevicesListResponse = {
  platform: "win32",
  devices: [
    {
      index: 3,
      name: "Headphones (XM5) [Loopback]",
      channels: 2,
      sample_rate: 48000,
      is_loopback: true,
    },
    {
      index: 2,
      name: "Headphones (XM5) Hands-Free [Loopback]",
      channels: 1,
      sample_rate: 16000,
      is_loopback: true,
    },
    {
      index: 4,
      name: "麦克风阵列 (Intel)",
      channels: 2,
      sample_rate: 48000,
      is_loopback: false,
    },
  ],
  defaults: {
    console_output: { endpoint_id: "ep_stereo", name: "Headphones (XM5)" },
    comm_output: { endpoint_id: "ep_hf", name: "Headphones (XM5) Hands-Free" },
    console_input: { endpoint_id: "ep_mic", name: "麦克风阵列 (Intel)" },
    comm_input: { endpoint_id: "ep_mic", name: "麦克风阵列 (Intel)" },
  },
  selected: {
    mic_device_name: "",
    loopback_device_name: "",
  },
};

function renderTopBar(overrides: Partial<Parameters<typeof TopControlBar>[0]> = {}) {
  return render(
    <TopControlBar
      meetingTitle="测试会议"
      onMeetingTitleChange={vi.fn()}
      onCommitTitle={vi.fn()}
      isRunning={true}
      hasMeeting={true}
      onToggleListen={vi.fn()}
      runtimeMode="light_cpu"
      onSwitchRuntimeMode={vi.fn()}
      language="zh_en"
      languagePresets={[{ code: "zh_en", label: "中英混搭", mode: "mixed" }]}
      onChangeLanguage={vi.fn()}
      models={{ asr_ready: true, speaker_ready: true, vad_ready: true }}
      modelAlertOverride=""
      modelDownloading={false}
      onDownloadModels={vi.fn()}
      audioDevices={{ local_mic: "麦克风阵列 (Intel)" }}
      meters={{ localRms: 0.05, remoteRms: 0, threshold: 0.002 }}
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
      {...overrides}
    />,
  );
}

describe("audio device selection and real capture status", () => {
  it("shows missing remote device warning instead of false listening state", () => {
    renderTopBar({
      audioDevices: { local_mic: "麦克风阵列 (Intel)" },
      enableMic: true,
      enableLoopback: true,
    });
    expect(screen.getByText("未检测到设备")).toBeInTheDocument();
    expect(screen.getByText(/未检测到可用的远端声音设备/)).toBeInTheDocument();
  });

  it("opens quick device popover from TopControlBar and refreshes device list", async () => {
    const onRefresh = vi.fn().mockResolvedValue(sampleDevicesInfo);
    const onSave = vi.fn().mockResolvedValue(undefined);
    renderTopBar({
      audioDevices: {
        local_mic: "麦克风阵列 (Intel)",
        remote_loopback: "Headphones (XM5) Hands-Free [Loopback]",
        remote_loopback_standby: "Headphones (XM5) [Loopback]",
      },
      audioDevicePreferences: { mic_device_name: "", loopback_device_name: "" },
      audioDevicesInfo: sampleDevicesInfo,
      onRefreshAudioDevices: onRefresh,
      onSaveAudioDevicePreferences: onSave,
    });

    expect(screen.queryByText("未检测到设备")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "选择音频设备" }));
    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/智能自动（同时监听默认播放 \+ 通信设备，推荐）/)).toBeInTheDocument();
  });

  it("renders active and standby loopback summary in AudioDeviceCard", async () => {
    const onRefresh = vi.fn().mockResolvedValue(sampleDevicesInfo);
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <AudioDeviceCard
        config={null}
        devicesInfo={sampleDevicesInfo}
        liveAudioDevices={{
          local_mic: "麦克风阵列 (Intel)",
          remote_loopback: "Headphones (XM5) Hands-Free [Loopback]",
          remote_loopback_standby: "Headphones (XM5) [Loopback]",
        }}
        onRefreshDevices={onRefresh}
        onSavePreferences={onSave}
      />,
    );

    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1));
    expect(screen.getByText("音频采集与耳机设备")).toBeInTheDocument();
    expect(
      screen.getByText(/远端=Headphones \(XM5\) Hands-Free \[Loopback\]（待命双端：Headphones \(XM5\) \[Loopback\]）/),
    ).toBeInTheDocument();
  });
});
