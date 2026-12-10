import { Progress, Typography } from "antd";
import type { DownloadProgressInfo } from "../../types/config";
import { formatBytes, formatEta, formatSpeed } from "../../utils/format";

interface ModelDownloadProgressProps {
  downloading: boolean;
  progress?: DownloadProgressInfo | null;
  fallbackText?: string;
  compact?: boolean;
}

export function ModelDownloadProgress({
  downloading,
  progress,
  fallbackText = "",
  compact = false,
}: ModelDownloadProgressProps) {
  const isFailed = progress?.phase === "failed";
  const isActive = downloading || Boolean(progress?.active);
  if (!isActive && !isFailed) {
    return null;
  }

  const hasPercent = typeof progress?.percent === "number" && Number.isFinite(progress.percent);
  const barPercent = isFailed
    ? Math.round(progress?.percent ?? 100)
    : progress?.phase === "extracting"
      ? 100
      : hasPercent
        ? Math.max(0, Math.min(100, Math.round(progress!.percent!)))
        : 100;

  const barStatus = isFailed ? "exception" : "active";
  const stageText = progress?.stage_message || fallbackText || "正在准备下载模型...";

  const metricParts: string[] = [];
  if (progress?.phase === "extracting") {
    metricParts.push("正在解压模型文件，请稍候...");
  } else if (!isFailed) {
    if (hasPercent) {
      metricParts.push(`${progress!.percent!.toFixed(1)}%`);
    }
    if ((progress?.downloaded_bytes ?? 0) > 0 || (progress?.total_bytes ?? 0) > 0) {
      if (progress?.total_bytes && progress.total_bytes > 0) {
        metricParts.push(
          `${formatBytes(progress.downloaded_bytes)} / ${formatBytes(progress.total_bytes)}`,
        );
      } else {
        metricParts.push(`已下载 ${formatBytes(progress?.downloaded_bytes ?? 0)}`);
      }
    }
    const speedLabel = formatSpeed(progress?.speed_bps);
    if (speedLabel) {
      metricParts.push(speedLabel);
    }
    const etaLabel = formatEta(progress?.eta_seconds);
    if (etaLabel) {
      metricParts.push(etaLabel);
    }
    if (metricParts.length === 0) {
      metricParts.push("正在连接下载源...");
    }
  }

  return (
    <div
      className={`download-progress-box ${compact ? "is-compact" : ""}`}
      data-testid="model-download-progress"
    >
      <div className="download-progress-head">
        <Typography.Text className="download-progress-stage" ellipsis={{ tooltip: stageText }}>
          {stageText}
        </Typography.Text>
        {progress && progress.total_items > 1 && (
          <span className="download-progress-step">
            {Math.min(progress.total_items, progress.completed_items + (progress.active ? 1 : 0))}/
            {progress.total_items}
          </span>
        )}
      </div>
      <Progress
        size="small"
        percent={barPercent}
        status={barStatus}
        showInfo={false}
        style={{ margin: "2px 0" }}
      />
      {metricParts.length > 0 && (
        <div className="download-progress-metrics">{metricParts.join(" · ")}</div>
      )}
    </div>
  );
}
