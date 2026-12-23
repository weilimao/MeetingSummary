import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TranscriptPanel } from "../components/transcript/TranscriptPanel";
import type { SpeakerProfile, TranscriptTurn } from "../types/meeting";

class FakeAudioElement {
  static instances: FakeAudioElement[] = [];
  src = "";
  paused = true;
  currentTime = 0;
  duration = 3.5;
  preload = "none";
  private listeners = new Map<string, Array<() => void>>();

  constructor() {
    FakeAudioElement.instances.push(this);
  }

  addEventListener(event: string, cb: () => void) {
    const list = this.listeners.get(event) || [];
    list.push(cb);
    this.listeners.set(event, list);
  }

  emit(event: string) {
    for (const cb of this.listeners.get(event) || []) {
      cb();
    }
  }

  play() {
    this.paused = false;
    this.emit("playing");
    return Promise.resolve();
  }

  pause() {
    this.paused = true;
    this.emit("pause");
  }

  removeAttribute(attr: string) {
    if (attr === "src") this.src = "";
  }

  load() {}
}

const speakers: SpeakerProfile[] = [
  { speaker_id: "spk_1", display_name: "发言人 1", role: "远端参会人" },
];

const sampleTurns: TranscriptTurn[] = [
  {
    turn_id: "turn_1",
    meeting_id: "mtg_1",
    channel: "remote_loopback",
    speaker_id: "spk_1",
    speaker_name: "发言人 1",
    speaker_role: "远端参会人",
    text: "第一条有录音",
    start_ms: 1000,
    end_ms: 3000,
    has_audio: true,
  },
  {
    turn_id: "turn_2",
    meeting_id: "mtg_1",
    channel: "remote_loopback",
    speaker_id: "spk_1",
    speaker_name: "发言人 1",
    speaker_role: "远端参会人",
    text: "第二条无录音",
    start_ms: 4000,
    end_ms: 6000,
    has_audio: false,
  },
  {
    turn_id: "turn_3",
    meeting_id: "mtg_1",
    channel: "remote_loopback",
    speaker_id: "spk_1",
    speaker_name: "发言人 1",
    speaker_role: "远端参会人",
    text: "第三条也有录音",
    start_ms: 7000,
    end_ms: 9000,
    has_audio: true,
  },
];

describe("TranscriptPanel turn audio playback and default-off switch", () => {
  beforeEach(() => {
    FakeAudioElement.instances = [];
    vi.stubGlobal("Audio", FakeAudioElement);
  });

  it("hides play buttons when has_audio is false and reuses a single Audio instance", () => {
    render(
      <TranscriptPanel
        turns={sampleTurns}
        speakers={speakers}
        onSelectSpeaker={vi.fn()}
        enableTurnAudio={false}
        onToggleTurnAudio={vi.fn()}
      />,
    );

    const playButtons = screen.getAllByRole("button", { name: "播放此条原声" });
    expect(playButtons).toHaveLength(2);

    fireEvent.click(playButtons[0]);
    expect(FakeAudioElement.instances).toHaveLength(1);
    expect(FakeAudioElement.instances[0].src).toBe("/api/meetings/mtg_1/turns/turn_1/audio");
    expect(screen.getByRole("button", { name: "暂停播放" })).toBeInTheDocument();

    // Clicking the other turn reuses the same Audio instance and swaps source.
    fireEvent.click(screen.getByRole("button", { name: "播放此条原声" }));
    expect(FakeAudioElement.instances).toHaveLength(1);
    expect(FakeAudioElement.instances[0].src).toBe("/api/meetings/mtg_1/turns/turn_3/audio");
  });

  it("renders default-off recording switch and emits toggle state", () => {
    const onToggle = vi.fn();
    render(
      <TranscriptPanel
        turns={sampleTurns}
        speakers={speakers}
        onSelectSpeaker={vi.fn()}
        enableTurnAudio={false}
        onToggleTurnAudio={onToggle}
      />,
    );

    const sw = screen.getByRole("switch", { name: "原声录音存储开关" });
    expect(sw).not.toBeChecked();
    fireEvent.click(sw);
    expect(onToggle).toHaveBeenCalledWith(true);
  });

  it("stops active playback when switching meetings", () => {
    const { rerender } = render(
      <TranscriptPanel
        turns={sampleTurns}
        speakers={speakers}
        onSelectSpeaker={vi.fn()}
      />,
    );

    fireEvent.click(screen.getAllByRole("button", { name: "播放此条原声" })[0]);
    expect(FakeAudioElement.instances[0].paused).toBe(false);

    rerender(
      <TranscriptPanel
        turns={[
          {
            ...sampleTurns[0],
            turn_id: "turn_other",
            meeting_id: "mtg_2",
          },
        ]}
        speakers={speakers}
        onSelectSpeaker={vi.fn()}
      />,
    );
    expect(FakeAudioElement.instances[0].paused).toBe(true);
    expect(FakeAudioElement.instances[0].src).toBe("");
  });
});
