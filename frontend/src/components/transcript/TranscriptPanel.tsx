import { UserOutlined } from "@ant-design/icons";
import { Empty, Tag, Typography } from "antd";
import { useEffect, useRef } from "react";
import type { SpeakerProfile, TranscriptTurn } from "../../types/meeting";
import { formatMs } from "../../utils/format";

interface TranscriptPanelProps {
  turns: TranscriptTurn[];
  speakers: SpeakerProfile[];
  onSelectSpeaker: (speaker: SpeakerProfile) => void;
}

export function TranscriptPanel({
  turns,
  speakers,
  onSelectSpeaker,
}: TranscriptPanelProps) {
  const listRef = useRef<HTMLDivElement | null>(null);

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
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          共 {turns.length} 条发言
        </Typography.Text>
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
            <Empty description="点击「开始监听」，即可实时采集腾讯会议声音并按角色转写" />
          </div>
        ) : (
          turns.map((t) => {
            const isMe = t.channel === "local_mic" || t.speaker_id === "local_me";
            return (
              <div key={t.turn_id} className={`turn-bubble ${isMe ? "me" : ""}`}>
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
                  <span className="turn-time-label">{formatMs(t.start_ms)}</span>
                </div>
                <div className="turn-bubble-text">{t.text}</div>
              </div>
            );
          })
        )}
      </div>
    </section>
  );
}
