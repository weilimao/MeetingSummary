import { Card, Typography } from "antd";
import { useEffect, useState } from "react";
import type {
  AppConfigPayload,
  AudioDevicePreferences,
  AudioDevicesListResponse,
} from "../../types/config";
import type { AudioDevicesInfo } from "../../types/meeting";
import { AudioDeviceFields } from "./AudioDeviceFields";

interface AudioDeviceCardProps {
  config: AppConfigPayload | null;
  devicesInfo: AudioDevicesListResponse | null;
  loading?: boolean;
  liveAudioDevices?: AudioDevicesInfo;
  onRefreshDevices: () => Promise<AudioDevicesListResponse>;
  onSavePreferences: (patch: Partial<AudioDevicePreferences>) => Promise<void>;
}

export function AudioDeviceCard({
  config,
  devicesInfo,
  loading = false,
  liveAudioDevices,
  onRefreshDevices,
  onSavePreferences,
}: AudioDeviceCardProps) {
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    onRefreshDevices().catch(() => {
      // Errors are surfaced inside AudioDeviceFields via devicesInfo.error.
    });
  }, [onRefreshDevices]);

  const preferences: AudioDevicePreferences = {
    mic_device_name: config?.audio_device_preferences?.mic_device_name || "",
    loopback_device_name: config?.audio_device_preferences?.loopback_device_name || "",
  };

  const activeLoopback =
    liveAudioDevices?.remote_loopback || devicesInfo?.active_devices?.remote_loopback || "";
  const standbyLoopback =
    liveAudioDevices?.remote_loopback_standby ||
    devicesInfo?.active_devices?.remote_loopback_standby ||
    "";
  const activeMic = liveAudioDevices?.local_mic || devicesInfo?.active_devices?.local_mic || "";

  const handleChange = async (patch: Partial<AudioDevicePreferences>) => {
    setSaving(true);
    setFeedback("");
    try {
      await onSavePreferences(patch);
      setFeedback("音频设备偏好已保存（若正在监听中，已立即热切换生效）。");
    } catch (err) {
      setFeedback(`切换设备失败：${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Card title="音频采集与耳机设备">
      <div className="settings-section">
        <AudioDeviceFields
          preferences={preferences}
          devicesInfo={devicesInfo}
          loading={loading}
          saving={saving}
          platform={config?.capabilities?.platform}
          onRefresh={() => {
            onRefreshDevices().catch(() => {});
          }}
          onChange={handleChange}
        />

        {(activeLoopback || activeMic) && (
          <Typography.Paragraph
            type="secondary"
            style={{ marginTop: 10, marginBottom: 0, fontSize: 12 }}
          >
            当前活跃采集：
            {activeMic ? ` 麦克风=${activeMic}` : ""}
            {activeLoopback ? ` ｜ 远端=${activeLoopback}` : ""}
            {standbyLoopback ? `（待命双端：${standbyLoopback}）` : ""}
          </Typography.Paragraph>
        )}
      </div>
      {feedback && <div className="settings-feedback">{feedback}</div>}
    </Card>
  );
}
