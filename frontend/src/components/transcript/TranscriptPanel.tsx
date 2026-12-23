import { UserOutlined } from "@ant-design/icons";
import { Empty, Space, Switch, Tag, Tooltip, Typography } from "antd";
import { useEffect, useRef } from "react";
import { useTurnAudioPlayer } from "../../hooks/useTurnAudioPlayer";
import type { SpeakerProfile, TranscriptTurn } from "../../types/meeting";
import { formatMs } from "../../utils/format";
import { TurnAudioButton } from "./TurnAudioButton";

interface TranscriptPanelProps {
  turns: TranscriptTurn[];
  speakers: SpeakerProfile[];
  onSelectSpeaker: (speaker: SpeakerProfile) => void;
  enableTurnAudio?: boolean;
  turnAudioSwitching?: boolean;
  onToggleTurnAudio?: (enabled: boolean) => void;
}

export function TranscriptPanel({
  turns,
  speakers,
  onSelectSpeaker,
  enableTurnAudio = false,
  turnAudioSwitching = false,
  onToggleTurnAudio,
}: TranscriptPanelProps) {
  const listRef = useRef<HTMLDivElement | null>(null);
  const meetingKey = turns[0]?.meeting_id || "";
  const player = useTurnAudioPlayer(meetingKey);

  useEffect(() => {
    const el = listRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [turns.length]);

  return (
    <section className="pane-card" aria-label="分角色逐字稿">
      <div className="pane-header">
        <span className="pane-title">分角色逐字稿</span>
        <div className="transcript-header-right">
          {onToggleTurnAudio && (
            <Tooltip
              title={
                enableTurnAudio
                  ? "逐字稿原声录音存储已开启：新识别的发言将保存 MP3 片段供逐条回放，点击可关闭"
                  : "逐字稿原声录音存储已关闭（默认）：仅保存文字，不占音频空间；开启后新发言可逐条播放"
              }
            >
              <Space size={6} style={{ paddingInline: 4 }}>
                <Switch
                  size="small"
                  checked={enableTurnAudio}
                  loading={turnAudioSwitching}
                  onChange={(checked) => onToggleTurnAudio(checked)}
                  aria-label="原声录音存储开关"
                />
                <span className="transcript-audio-switch-label">录音存储</span>
              </Space>
            </Tooltip>
          )}
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            共 {turns.length} 条发言
          </Typography.Text>
        </div>
      </div>

      <div className="speaker-strip">
        {speakers.length === 0 ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            开始监听后将自动识别「我」与远端发言人声纹角色
          </Typography.Text>
        ) : (
          speakers.map((sp) => {
            const isLocal =
              sp.is_local_user ||
              sp.speaker_id === "local_me" ||
              sp.speaker_id.startsWith("local_");
            return (
              <Tag
                key={sp.speaker_id}
                color={isLocal ? "blue" : "default"}
                icon={<UserOutlined />}
                style={{ cursor: "pointer", marginInlineEnd: 0 }}
                onClick={() => onSelectSpeaker(sp)}
                title="点击修改姓名或角色"
              >
                {sp.display_name}
                {sp.role ? ` (${sp.role})` : ""}
              </Tag>
            );
          })
        )}
      </div>

      <div className="transcript-stream" ref={listRef}>
        {turns.length === 0 ? (
          <div style={{ margin: "auto" }}>
            <Empty description="点击「开始监听」，即可实时采集会议声音并按角色转写" />
          </div>
        ) : (
          turns.map((t) => {
            const isMe = t.channel === "local_mic" || t.speaker_id === "local_me";
            const isAudioActive = player.activeTurnId === t.turn_id;
            const hasAudioError = player.errorTurnId === t.turn_id;
            return (
              <div
                key={t.turn_id}
                className={`turn-bubble ${isMe ? "me" : ""}${isAudioActive ? " audio-active" : ""}`}
              >
                <div className="turn-bubble-meta">
                  <button
                    type="button"
                    className="turn-speaker-btn"
                    onClick={() =>
                      onSelectSpeaker({
                        speaker_id: t.speaker_id,
                        display_name: t.speaker_name,
                        role: t.speaker_role || "",
                      })
                    }
                  >
                    {t.speaker_name}
                    {t.speaker_role && (
                      <span className="turn-role-label">({t.speaker_role})</span>
                    )}
                  </button>
                  <div className="turn-meta-right">
                    {t.has_audio && (
                      <TurnAudioButton
                        isActive={isAudioActive}
                        isPlaying={isAudioActive && player.isPlaying}
                        isLoading={isAudioActive && player.isLoading}
                        hasError={hasAudioError}
                        currentTime={isAudioActive ? player.currentTime : 0}
                        duration={isAudioActive ? player.duration : 0}
                        onClick={() => player.togglePlay(t.meeting_id, t.turn_id)}
                      />
                    )}
                    <span className="turn-time-label">{formatMs(t.start_ms)}</span>
                  </div>
                </div>
                <div className="turn-bubble-text">{t.text}</div>
                {isAudioActive && !hasAudioError && (
                  <div className="turn-audio-progress" aria-hidden="true">
                    <div
                      className="turn-audio-progress-bar"
                      style={{ width: `${player.progress}%` }}
                    />
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
