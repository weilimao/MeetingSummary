import type { MeetingListItem } from "../types/meeting";
import { formatMeetingTimeRange } from "./format";

export type MeetingMcpContentKind = "incremental" | "final" | "transcript";

export interface MeetingMcpOptionMeta {
  kind: MeetingMcpContentKind;
  label: string;
  description: string;
  available: boolean;
  availabilityBadge: string;
}

const KIND_LABELS: Record<MeetingMcpContentKind, string> = {
  incremental: "增量会议纪要",
  final: "完整会议纪要",
  transcript: "逐字稿",
};

/**
 * Derive availability and display metadata for the three MCP prompt options of a meeting.
 */
export function getMeetingMcpOptions(meeting: MeetingListItem): MeetingMcpOptionMeta[] {
  const incAvailable = Boolean(meeting.has_incremental_summary);
  const incCount = Math.max(1, meeting.incremental_summary_count || 1);
  const finalAvailable = Boolean(meeting.has_final_summary);
  const turnCount = Math.max(0, meeting.turn_count ?? 0);
  const transcriptAvailable = turnCount > 0;

  return [
    {
      kind: "incremental",
      label: KIND_LABELS.incremental,
      description: "通过 MCP 读取会议过程中持续汇总的实时增量纪要。",
      available: incAvailable,
      availabilityBadge: incAvailable ? `已生成 ${incCount} 次` : "暂无内容",
    },
    {
      kind: "final",
      label: KIND_LABELS.final,
      description: "通过 MCP 读取结构化整理后的完整会议纪要终版。",
      available: finalAvailable,
      availabilityBadge: finalAvailable ? "已生成完整纪要" : "暂无内容",
    },
    {
      kind: "transcript",
      label: KIND_LABELS.transcript,
      description: "通过 MCP 读取分角色发言逐字稿原文，适合精准追溯细节。",
      available: transcriptAvailable,
      availabilityBadge: transcriptAvailable ? `共 ${turnCount} 条发言` : "暂无内容",
    },
  ];
}

/**
 * Build a ready-to-paste prompt guiding an external AI client to fetch the selected
 * meeting content via the `ai-meeting-summary` MCP service.
 */
export function buildMeetingMcpPrompt(
  meeting: MeetingListItem,
  kind: MeetingMcpContentKind,
): string {
  const title = (meeting.title || "").trim() || "未命名会议";
  const timeRange = formatMeetingTimeRange(meeting.started_at, meeting.ended_at);
  const isLive =
    meeting.is_actually_running !== undefined
      ? Boolean(meeting.is_actually_running)
      : meeting.status === "running";
  const turnCount = Math.max(0, meeting.turn_count ?? 0);
  const kindLabel = KIND_LABELS[kind];

  const lines: string[] = [
    `请通过本地 MCP 服务（ai-meeting-summary）读取以下会议的「${kindLabel}」，获取内容后请先简要确认已读取到的核心主题，并等待我的进一步提问或指令：`,
    "",
    `- 会议主题：${title}`,
    `- 会议 ID：${meeting.meeting_id}`,
  ];

  if (timeRange) {
    lines.push(`- 会议时间：${timeRange}`);
  }
  if (isLive) {
    lines.push("- 会议状态：正在进行中（支持实时读取当前最新内容）");
  }

  lines.push("", "获取方式（请调用 MCP 工具）：");

  if (kind === "transcript") {
    lines.push("- 工具名称：`get_meeting_transcript`");
    lines.push(`- 参数：\`{"meeting_id": "${meeting.meeting_id}", "offset": 0, "limit": 500}\``);
    if (turnCount > 500) {
      lines.push(
        `- 分页提示：本场会议共 ${turnCount} 条发言，单次最多返回 500 条，请继续递增 \`offset\` 分页拉取直至获取全部内容。`,
      );
    }
  } else {
    const summaryType = kind === "incremental" ? "incremental" : "final";
    lines.push("- 工具名称：`get_meeting_summary`");
    lines.push(
      `- 参数：\`{"meeting_id": "${meeting.meeting_id}", "summary_type": "${summaryType}"}\``,
    );
    lines.push(
      `- 备选资源 URI：\`meeting://${meeting.meeting_id}/summary/${summaryType}\``,
    );
  }

  return lines.join("\n");
}
