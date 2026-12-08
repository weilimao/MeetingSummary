import { useCallback, useEffect, useRef, useState } from "react";
import { meetingApi } from "../api/meetingApi";
import { streamSseEvents } from "../api/sseClient";
import { subscribeEvents } from "../api/wsClient";
import type { AudioChannelsConfig } from "../types/config";
import type { QaStreamEvent, SummarizeStreamEvent } from "../types/events";
import type {
  AudioDevicesInfo,
  DetailLevel,
  MeetingListItem,
  MeetingSummary,
  MergedSourceKind,
  PreferSummaryKind,
  SaveBannerInfo,
  SingleQaSourceKind,
  SpeakerProfile,
  SummaryKind,
  SummaryViewMode,
  TranscriptTurn,
} from "../types/meeting";

export interface AudioMeterState {
  localRms: number;
  remoteRms: number;
  threshold: number;
}

const DEFAULT_METERS: AudioMeterState = { localRms: 0, remoteRms: 0, threshold: 0.008 };

interface UseMeetingWorkspaceOptions {
  onAudioChannelsSync?: (channels: AudioChannelsConfig) => void;
}

export function useMeetingWorkspace(options?: UseMeetingWorkspaceOptions) {
  const [currentMeetingId, setCurrentMeetingId] = useState<string | null>(null);
  const [meetingTitle, setMeetingTitle] = useState<string>("腾讯会议纪要");
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [isSummarizing, setIsSummarizing] = useState<boolean>(false);
  const [turns, setTurns] = useState<TranscriptTurn[]>([]);
  const [speakers, setSpeakers] = useState<SpeakerProfile[]>([]);
  const [summaries, setSummaries] = useState<{
    final: MeetingSummary | null;
    incremental: MeetingSummary | null;
  }>({ final: null, incremental: null });
  const [activeSummaryTab, setActiveSummaryTab] = useState<SummaryKind>("final");
  const [summaryViewMode, setSummaryViewMode] = useState<SummaryViewMode>("rendered");
  const [streamingSummaryText, setStreamingSummaryText] = useState<string>("");
  const [summaryProgress, setSummaryProgress] = useState<string>("");
  const [qaQuestion, setQaQuestion] = useState<string>("");
  const [qaAnswer, setQaAnswer] = useState<string>("");
  const [qaLoading, setQaLoading] = useState<boolean>(false);
  const [historyList, setHistoryList] = useState<MeetingListItem[]>([]);
  const [audioDevices, setAudioDevices] = useState<AudioDevicesInfo>({});
  const [meters, setMeters] = useState<AudioMeterState>(DEFAULT_METERS);
  const [pipelineError, setPipelineError] = useState<string>("");
  const [saveBanner, setSaveBanner] = useState<SaveBannerInfo | null>(null);

  const currentMeetingIdRef = useRef<string | null>(null);
  currentMeetingIdRef.current = currentMeetingId;
  const onAudioChannelsSyncRef = useRef(options?.onAudioChannelsSync);
  onAudioChannelsSyncRef.current = options?.onAudioChannelsSync;

  const refreshHistoryList = useCallback(async () => {
    const data = await meetingApi.list(30);
    setHistoryList(data.meetings || []);
  }, []);

  const syncSpeakersFromTurns = useCallback((items: TranscriptTurn[]): SpeakerProfile[] => {
    const map = new Map<string, SpeakerProfile>();
    for (const t of items) {
      map.set(t.speaker_id, {
        speaker_id: t.speaker_id,
        display_name: t.speaker_name,
        role: t.speaker_role || "",
        is_local_user: t.channel === "local_mic" || t.speaker_id.startsWith("local_"),
      });
    }
    return Array.from(map.values());
  }, []);

  const loadMeeting = useCallback(
    async (meetingId: string, preferredKind?: SummaryKind) => {
      const data = await meetingApi.getDetail(meetingId);
      const loadedTurns = data.turns || [];
      const list = data.summaries || [];
      const latestFinal =
        data.latest_final_summary || list.find((s) => !s.is_incremental) || null;
      const latestInc =
        data.latest_incremental_summary || list.find((s) => s.is_incremental) || null;

      setCurrentMeetingId(meetingId);
      setMeetingTitle(data.meeting.title);
      setTurns(loadedTurns);
      setSpeakers(syncSpeakersFromTurns(loadedTurns));
      setSummaries({ final: latestFinal, incremental: latestInc });
      setStreamingSummaryText("");

      if (preferredKind) {
        setActiveSummaryTab(preferredKind);
      } else if (latestFinal) {
        setActiveSummaryTab("final");
      } else if (latestInc) {
        setActiveSummaryTab("incremental");
      } else {
        setActiveSummaryTab("final");
      }

      const isLive =
        data.is_actually_running !== undefined
          ? Boolean(data.is_actually_running)
          : data.meeting.status === "running";
      setIsRunning(isLive);
      if (!isLive) {
        setMeters(DEFAULT_METERS);
      }
    },
    [syncSpeakersFromTurns],
  );

  useEffect(() => {
    const bootstrap = async () => {
      try {
        const active = await meetingApi.getActive();
        if (active.audio_channels) {
          onAudioChannelsSyncRef.current?.(active.audio_channels);
        }
        if (active.active) {
          setAudioDevices(active.audio_devices || {});
          await loadMeeting(active.active.meeting_id);
        }
        await refreshHistoryList();
      } catch {
        // Initial load errors surface when user interacts.
      }
    };
    bootstrap();
  }, [loadMeeting, refreshHistoryList]);

  useEffect(() => {
    const unsubscribe = subscribeEvents((msg) => {
      const activeId = currentMeetingIdRef.current;
      if (!activeId || msg.payload.meeting_id !== activeId) return;

      if (msg.topic === "transcript.turn") {
        const turn = msg.payload;
        setTurns((prev) => [...prev, turn]);
        setSpeakers((prev) => {
          const next = new Map(prev.map((sp) => [sp.speaker_id, sp]));
          next.set(turn.speaker_id, {
            speaker_id: turn.speaker_id,
            display_name: turn.speaker_name,
            role: turn.speaker_role || "",
            is_local_user: turn.channel === "local_mic" || turn.speaker_id.startsWith("local_"),
          });
          return Array.from(next.values());
        });
      } else if (msg.topic === "speaker.renamed") {
        const p = msg.payload;
        const sourceId = p.source_speaker_id || p.speaker_id;
        setSpeakers((prev) => {
          const next = new Map(prev.map((sp) => [sp.speaker_id, sp]));
          if (sourceId !== p.speaker_id) next.delete(sourceId);
          next.set(p.speaker_id, {
            speaker_id: p.speaker_id,
            display_name: p.display_name,
            role: p.role || "",
            is_local_user: p.speaker_id === "local_me" || p.speaker_id.startsWith("local_"),
          });
          return Array.from(next.values());
        });
        setTurns((prev) =>
          prev.map((t) =>
            t.speaker_id === sourceId || t.speaker_id === p.speaker_id
              ? { ...t, speaker_id: p.speaker_id, speaker_name: p.display_name, speaker_role: p.role || "" }
              : t,
          ),
        );
      } else if (msg.topic === "summary.updated") {
        const kind: SummaryKind = msg.payload.is_incremental ? "incremental" : "final";
        setSummaries((prev) => ({ ...prev, [kind]: msg.payload }));
        refreshHistoryList().catch(() => {});
      } else if (msg.topic === "meeting.status") {
        const running = msg.payload.status === "running";
        setIsRunning(running);
        if (!running) setMeters(DEFAULT_METERS);
      } else if (msg.topic === "audio.level") {
        setMeters({
          localRms: msg.payload.local_rms || 0,
          remoteRms: msg.payload.remote_rms || 0,
          threshold: msg.payload.threshold || 0.002,
        });
      } else if (msg.topic === "audio.channels") {
        setAudioDevices(msg.payload.audio_devices || {});
        onAudioChannelsSyncRef.current?.({
          enable_mic: msg.payload.enable_mic,
          enable_loopback: msg.payload.enable_loopback,
        });
      } else if (msg.topic === "pipeline.error") {
        setPipelineError(msg.payload.message);
      }
    });
    return unsubscribe;
  }, [refreshHistoryList]);

  const toggleListening = useCallback(async () => {
    if (!isRunning) {
      const res = await meetingApi.start(meetingTitle);
      setCurrentMeetingId(res.meeting.meeting_id);
      setTurns([]);
      setSpeakers([]);
      setSummaries({ final: null, incremental: null });
      setActiveSummaryTab("final");
      setStreamingSummaryText("");
      setSummaryProgress("");
      setPipelineError("");
      setQaQuestion("");
      setQaAnswer("");
      setSaveBanner(null);
      setAudioDevices(res.audio_devices || {});
      setIsRunning(true);
      await refreshHistoryList();
      return;
    }

    let stopRes;
    try {
      stopRes = await meetingApi.stop({
        title: meetingTitle,
        meeting_id: currentMeetingId,
      });
    } catch (err) {
      setIsRunning(false);
      setMeters(DEFAULT_METERS);
      await refreshHistoryList();
      throw err;
    }
    setIsRunning(false);
    setMeters(DEFAULT_METERS);
    await loadMeeting(stopRes.meeting.meeting_id);
    await refreshHistoryList();
    const incCnt = stopRes.incremental_summary_count ?? 0;
    const finCnt = stopRes.final_summary_count ?? 0;
    const turnCnt = stopRes.turn_count ?? turns.length;
    setSaveBanner({
      meetingId: stopRes.meeting.meeting_id,
      title: stopRes.meeting.title,
      turnCount: turnCnt,
      incCount: incCnt,
      finCount: finCnt,
    });
  }, [currentMeetingId, isRunning, loadMeeting, meetingTitle, refreshHistoryList, turns.length]);

  const commitTitleChange = useCallback(
    async (nextTitle: string) => {
      const trimmed = nextTitle.trim();
      if (!currentMeetingId || !trimmed) return;
      try {
        await meetingApi.updateTitle(currentMeetingId, trimmed);
        await refreshHistoryList();
      } catch (err) {
        setPipelineError(`标题保存失败：${(err as Error).message}`);
      }
    },
    [currentMeetingId, refreshHistoryList],
  );

  const renameMeeting = useCallback(
    async (meetingId: string, nextTitle: string) => {
      const trimmed = nextTitle.trim();
      if (!trimmed) {
        throw new Error("会议名称不能为空");
      }
      const res = await meetingApi.updateTitle(meetingId, trimmed);
      const updatedTitle = res.meeting?.title || trimmed;
      if (currentMeetingIdRef.current === meetingId) {
        setMeetingTitle(updatedTitle);
      }
      setSaveBanner((prev) =>
        prev && prev.meetingId === meetingId ? { ...prev, title: updatedTitle } : prev,
      );
      await refreshHistoryList();
      return res.meeting;
    },
    [refreshHistoryList],
  );

  const deleteMeeting = useCallback(
    async (meetingId: string) => {
      await meetingApi.deleteMeeting(meetingId);
      if (currentMeetingIdRef.current === meetingId) {
        setCurrentMeetingId(null);
        setMeetingTitle("腾讯会议纪要");
        setIsRunning(false);
        setTurns([]);
        setSpeakers([]);
        setSummaries({ final: null, incremental: null });
        setStreamingSummaryText("");
        setSummaryProgress("");
        setQaQuestion("");
        setQaAnswer("");
        setSaveBanner(null);
        setPipelineError("");
        setMeters(DEFAULT_METERS);
      }
      setSaveBanner((prev) => (prev && prev.meetingId === meetingId ? null : prev));
      await refreshHistoryList();
    },
    [refreshHistoryList],
  );

  const importMeetings = useCallback(
    async (files: Array<{ filename: string; content: string }>) => {
      const res = await meetingApi.importMeetings(files);
      await refreshHistoryList();
      return res;
    },
    [refreshHistoryList],
  );

  const runSummary = useCallback(
    async (incremental: boolean, detailLevel: DetailLevel) => {
      if (!currentMeetingId || isSummarizing) return;
      if (incremental) {
        setActiveSummaryTab("incremental");
        setSummaryProgress("正在调用 AI 生成实时增量纪要，请稍候...");
        try {
          const res = await meetingApi.summarizeIncremental(currentMeetingId, detailLevel);
          setSummaries((prev) => ({ ...prev, incremental: res.summary }));
          setSummaryProgress("");
          await refreshHistoryList();
        } catch (err) {
          setSummaryProgress(`生成失败：${(err as Error).message}`);
        }
        return;
      }

      setActiveSummaryTab("final");
      setIsSummarizing(true);
      setStreamingSummaryText("");
      setSummaryProgress("正在准备分章节深度纪要，按章节流式输出中...");
      let accumulated = "";

      try {
        await streamSseEvents<SummarizeStreamEvent>(
          `/api/meetings/${encodeURIComponent(currentMeetingId)}/summarize/stream`,
          { incremental: false, detail_level: detailLevel },
          (payload) => {
            if (payload.event === "status" && payload.message) {
              setSummaryProgress(payload.message);
            } else if (payload.event === "section_start") {
              setSummaryProgress(`正在分步生成 [${payload.index}/${payload.total}]：${payload.title}...`);
            } else if (payload.event === "delta" && payload.delta) {
              accumulated += payload.delta;
              setStreamingSummaryText(accumulated);
            } else if (payload.event === "done" && payload.summary) {
              accumulated = payload.summary.content_markdown;
              setSummaries((prev) => ({ ...prev, final: payload.summary ?? null }));
              setStreamingSummaryText(accumulated);
              setSummaryProgress(
                `分章节会议纪要生成完成（共覆盖 ${payload.summary.turn_count_covered} 条发言，已保存）。`,
              );
            } else if (payload.event === "error") {
              throw new Error(payload.error || "未知流式生成错误");
            }
          },
        );
      } catch (err) {
        const message = (err as Error).message;
        const notice = accumulated
          ? `${accumulated}\n\n[生成中断：${message}]`
          : `生成失败：${message}`;
        setSummaries((prev) =>
          prev.final
            ? prev
            : {
                ...prev,
                final: {
                  meeting_id: currentMeetingId,
                  is_incremental: false,
                  content_markdown: notice,
                  model_used: "-",
                  turn_count_covered: 0,
                },
              },
        );
        setSummaryProgress(`生成失败：${message}`);
      } finally {
        setIsSummarizing(false);
        setStreamingSummaryText("");
        refreshHistoryList().catch(() => {});
      }
    },
    [currentMeetingId, isSummarizing, refreshHistoryList],
  );

  const askQuestion = useCallback(
    async (
      question: string,
      options?: {
        mergedMeetingIds?: string[];
        preferKind?: PreferSummaryKind;
        sourceOverrides?: Record<string, MergedSourceKind>;
        singleSourceKind?: SingleQaSourceKind;
      },
    ) => {
      const q = question.trim();
      const mergedMeetingIds = options?.mergedMeetingIds;
      const useMerged = Boolean(mergedMeetingIds && mergedMeetingIds.length > 0);
      if (!q || (!useMerged && !currentMeetingId)) return;
      setQaLoading(true);
      setQaQuestion(q);
      setQaAnswer("思考中...");
      let collected = "";
      try {
        const endpoint = useMerged
          ? "/api/meetings/merged/qa/stream"
          : `/api/meetings/${encodeURIComponent(currentMeetingId!)}/qa/stream`;
        const payloadBody = useMerged
          ? {
              meeting_ids: mergedMeetingIds,
              question: q,
              prefer_kind: options?.preferKind || "auto",
              source_overrides: options?.sourceOverrides || {},
            }
          : { question: q, source_kind: options?.singleSourceKind || "turns" };
        await streamSseEvents<QaStreamEvent>(
          endpoint,
          payloadBody,
          (payload) => {
            if (payload.delta) {
              collected += payload.delta;
              setQaAnswer(collected);
            } else if (payload.error) {
              setQaAnswer(`追问失败: ${payload.error}`);
            }
          },
        );
      } catch (err) {
        setQaAnswer(`追问失败: ${(err as Error).message}`);
      } finally {
        setQaLoading(false);
      }
    },
    [currentMeetingId],
  );

  const clearQaAnswer = useCallback(() => {
    setQaQuestion("");
    setQaAnswer("");
  }, []);

  const activeSummaryMarkdown =
    isSummarizing && activeSummaryTab === "final"
      ? streamingSummaryText
      : summaries[activeSummaryTab]?.content_markdown || "";

  return {
    currentMeetingId,
    meetingTitle,
    setMeetingTitle,
    commitTitleChange,
    isRunning,
    isSummarizing,
    turns,
    speakers,
    summaries,
    activeSummaryTab,
    setActiveSummaryTab,
    summaryViewMode,
    setSummaryViewMode,
    activeSummaryMarkdown,
    summaryProgress,
    setSummaryProgress,
    qaQuestion,
    qaAnswer,
    qaLoading,
    clearQaAnswer,
    historyList,
    audioDevices,
    setAudioDevices,
    meters,
    pipelineError,
    setPipelineError,
    saveBanner,
    setSaveBanner,
    refreshHistoryList,
    loadMeeting,
    renameMeeting,
    deleteMeeting,
    importMeetings,
    toggleListening,
    runSummary,
    askQuestion,
  };
}
