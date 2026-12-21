import { ReloadOutlined } from "@ant-design/icons";
import { Button, Select, Space, Typography } from "antd";
import type { DefaultOptionType } from "antd/es/select";
import { useMemo } from "react";
import type { AudioDevicePreferences, AudioDevicesListResponse } from "../../types/config";

interface AudioDeviceFieldsProps {
  preferences: AudioDevicePreferences;
  devicesInfo: AudioDevicesListResponse | null;
  loading?: boolean;
  saving?: boolean;
  platform?: string;
  compact?: boolean;
  onRefresh: () => void;
  onChange: (patch: Partial<AudioDevicePreferences>) => void;
}

const MODE_AUTO = "auto";
const MODE_CONSOLE = "console";
const MODE_COMMUNICATIONS = "communications";

function normalizeSelectValue(raw?: string): string {
  const trimmed = (raw || "").trim();
  if (!trimmed) return MODE_AUTO;
  const lowered = trimmed.toLowerCase();
  if (lowered === MODE_AUTO || lowered === MODE_CONSOLE || lowered === MODE_COMMUNICATIONS) {
    return lowered;
  }
  return trimmed;
}

function stripLoopbackTag(name: string): string {
  return name.replace(/\s*\[Loopback\]\s*$/i, "").trim();
}

export function AudioDeviceFields({
  preferences,
  devicesInfo,
  loading = false,
  saving = false,
  platform,
  compact = false,
  onRefresh,
  onChange,
}: AudioDeviceFieldsProps) {
  const effectivePlatform = devicesInfo?.platform || platform || "win32";
  const isMacOS = effectivePlatform === "darwin";
  const defaults = devicesInfo?.defaults;
  const rawDevices = devicesInfo?.devices || [];

  const loopbackOptions = useMemo<DefaultOptionType[]>(() => {
    const loopbacks = rawDevices.filter((d) => d.is_loopback);
    const consoleName = defaults?.console_output?.name || "";
    const commName = defaults?.comm_output?.name || "";
    const isDualDiff =
      Boolean(defaults?.console_output?.endpoint_id) &&
      Boolean(defaults?.comm_output?.endpoint_id) &&
      defaults?.console_output?.endpoint_id !== defaults?.comm_output?.endpoint_id;

    const autoLabel = isMacOS
      ? "智能自动（优先系统直采 / 虚拟声卡）"
      : isDualDiff
        ? "智能自动（同时监听默认播放 + 通信设备，推荐）"
        : "智能自动（跟随系统默认播放/通信设备，推荐）";

    const modeItems: DefaultOptionType[] = [{ label: autoLabel, value: MODE_AUTO }];
    if (!isMacOS) {
      modeItems.push({
        label: consoleName ? `仅默认播放设备（${consoleName}）` : "仅默认播放设备",
        value: MODE_CONSOLE,
      });
      modeItems.push({
        label: commName ? `仅默认通信设备（${commName}）` : "仅默认通信设备",
        value: MODE_COMMUNICATIONS,
      });
    }

    const deviceItems: DefaultOptionType[] = loopbacks.map((d) => {
      const base = stripLoopbackTag(d.name);
      const tags: string[] = [];
      if (!isMacOS && consoleName && base.toLowerCase() === consoleName.toLowerCase()) {
        tags.push("默认播放");
      }
      if (!isMacOS && commName && base.toLowerCase() === commName.toLowerCase()) {
        tags.push("默认通信");
      }
      return {
        label: tags.length > 0 ? `${d.name}（${tags.join(" / ")}）` : d.name,
        value: d.name,
      };
    });

    const currentVal = normalizeSelectValue(preferences.loopback_device_name);
    if (
      ![MODE_AUTO, MODE_CONSOLE, MODE_COMMUNICATIONS].includes(currentVal) &&
      !deviceItems.some((item) => item.value === currentVal)
    ) {
      deviceItems.unshift({
        label: `${currentVal}（当前未连接）`,
        value: currentVal,
      });
    }

    const groups: DefaultOptionType[] = [{ label: "自动策略", options: modeItems }];
    if (deviceItems.length > 0) {
      groups.push({ label: "指定扬声器 / 耳机 Loopback 设备", options: deviceItems });
    }
    return groups;
  }, [defaults, isMacOS, preferences.loopback_device_name, rawDevices]);

  const micOptions = useMemo<DefaultOptionType[]>(() => {
    const mics = rawDevices.filter((d) => !d.is_loopback);
    const consoleName = defaults?.console_input?.name || "";
    const commName = defaults?.comm_input?.name || "";

    const modeItems: DefaultOptionType[] = [
      {
        label: consoleName ? `跟随默认麦克风（${consoleName}）` : "跟随系统默认麦克风",
        value: MODE_AUTO,
      },
    ];
    if (!isMacOS) {
      modeItems.push({
        label: commName ? `跟随默认通信麦克风（${commName}）` : "跟随默认通信麦克风",
        value: MODE_COMMUNICATIONS,
      });
    }

    const deviceItems: DefaultOptionType[] = mics.map((d) => {
      const tags: string[] = [];
      if (!isMacOS && consoleName && d.name.toLowerCase() === consoleName.toLowerCase()) {
        tags.push("默认");
      }
      if (!isMacOS && commName && d.name.toLowerCase() === commName.toLowerCase()) {
        tags.push("通信");
      }
      return {
        label: tags.length > 0 ? `${d.name}（${tags.join(" / ")}）` : d.name,
        value: d.name,
      };
    });

    const currentVal = normalizeSelectValue(preferences.mic_device_name);
    if (
      ![MODE_AUTO, MODE_COMMUNICATIONS].includes(currentVal) &&
      !deviceItems.some((item) => item.value === currentVal)
    ) {
      deviceItems.unshift({
        label: `${currentVal}（当前未连接）`,
        value: currentVal,
      });
    }

    const groups: DefaultOptionType[] = [{ label: "自动策略", options: modeItems }];
    if (deviceItems.length > 0) {
      groups.push({ label: "指定麦克风设备", options: deviceItems });
    }
    return groups;
  }, [defaults, isMacOS, preferences.mic_device_name, rawDevices]);

  const loopbackValue = normalizeSelectValue(preferences.loopback_device_name);
  const micValue = normalizeSelectValue(preferences.mic_device_name);

  return (
    <Space orientation="vertical" size={compact ? 10 : 12} style={{ width: "100%" }}>
      <div className="field-block">
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
          }}
        >
          <span className="field-label">远端声音采集设备（耳机 / 扬声器 Loopback）</span>
          <Button
            size="small"
            type="text"
            icon={<ReloadOutlined />}
            loading={loading}
            onClick={onRefresh}
          >
            刷新设备
          </Button>
        </div>
        <Select
          style={{ width: "100%" }}
          value={loopbackValue}
          options={loopbackOptions}
          loading={loading || saving}
          disabled={saving}
          showSearch
          optionFilterProp="label"
          onChange={(val) =>
            onChange({ loopback_device_name: val === MODE_AUTO ? "" : String(val) })
          }
          aria-label="远端声音采集设备"
        />
        <span className="field-hint">
          {isMacOS
            ? "未指定时优先使用 CoreAudio 系统直采，否则使用 BlackHole 等虚拟声卡。"
            : "「智能自动」同时监听默认播放与通信设备，插拔或切换耳机后约 2 秒内自动重连。"}
        </span>
      </div>

      <div className="field-block">
        <span className="field-label">本地麦克风设备</span>
        <Select
          style={{ width: "100%" }}
          value={micValue}
          options={micOptions}
          loading={loading || saving}
          disabled={saving}
          showSearch
          optionFilterProp="label"
          onChange={(val) => onChange({ mic_device_name: val === MODE_AUTO ? "" : String(val) })}
          aria-label="本地麦克风设备"
        />
        {!isMacOS && (
          <span className="field-hint">
            使用蓝牙耳机开会时，建议麦克风固定为电脑自带「麦克风阵列」，避免蓝牙强制切入免提通话降低音质。
          </span>
        )}
      </div>

      {devicesInfo?.error && (
        <Typography.Text type="danger" style={{ fontSize: 12 }}>
          枚举音频设备失败：{devicesInfo.error}
        </Typography.Text>
      )}
    </Space>
  );
}
