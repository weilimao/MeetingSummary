import {
  ExclamationCircleOutlined,
  LoadingOutlined,
  PauseCircleOutlined,
  PlayCircleOutlined,
} from "@ant-design/icons";
import { Tooltip } from "antd";

interface TurnAudioButtonProps {
  isActive: boolean;
  isPlaying: boolean;
  isLoading: boolean;
  hasError: boolean;
  currentTime: number;
  duration: number;
  onClick: () => void;
}

function formatShortSec(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.floor(seconds);
  const mm = Math.floor(total / 60);
  const ss = total % 60;
  return `${mm}:${String(ss).padStart(2, "0")}`;
}

export function TurnAudioButton({
  isActive,
  isPlaying,
  isLoading,
  hasError,
  currentTime,
  duration,
  onClick,
}: TurnAudioButtonProps) {
  let icon = <PlayCircleOutlined />;
  let tooltip = "播放此条原声";
  let ariaLabel = "播放此条原声";

  if (hasError) {
    icon = <ExclamationCircleOutlined />;
    tooltip = "音频加载失败或已被清理，点击重试";
    ariaLabel = "音频加载失败，点击重试";
  } else if (isActive && isLoading) {
    icon = <LoadingOutlined />;
    tooltip = "音频加载中...";
    ariaLabel = "音频加载中";
  } else if (isActive && isPlaying) {
    icon = <PauseCircleOutlined />;
    tooltip = "暂停播放";
    ariaLabel = "暂停播放";
  }

  const label =
    isActive && (isPlaying || currentTime > 0)
      ? `${formatShortSec(currentTime)}${duration > 0 ? ` / ${formatShortSec(duration)}` : ""}`
      : hasError
        ? "播放失败"
        : "";

  return (
    <Tooltip title={tooltip}>
      <button
        type="button"
        className={`turn-audio-btn${isActive ? " is-active" : ""}${hasError ? " is-error" : ""}`}
        onClick={onClick}
        aria-label={ariaLabel}
        aria-pressed={isActive && isPlaying}
      >
        {icon}
        {label && <span className="turn-audio-time">{label}</span>}
      </button>
    </Tooltip>
  );
}
