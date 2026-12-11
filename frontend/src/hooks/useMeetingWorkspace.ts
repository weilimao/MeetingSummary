import { useCallback, useEffect, useRef, useState } from "react";
import { meetingApi } from "../api/meetingApi";
import { streamSseEvents } from "../api/sseClient";
import { subscribeEvents } from "../api/wsClient";
import type { AudioChannelsConfig } from "../types/config";
import { formatDefaultMeetingTitle, isDefaultMeetingTitle } from "../utils/format";
import type { QaStreamEvent, SummarizeStreamEvent } from "../types/events";
import type {
  AudioDevicesInfo,
  DetailLevel,
  MeetingListItem,
  MeetingSummary,
  MergedSourceKind,
  PreferSummaryKind,
  QaConversationTurn,
  QaHistoryMessage,
  QaMode,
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
  const [meetingTitle, setMeetingTitle] = useState<string>(() => formatDefaultMeetingTitle());
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [isStopping, setIsStopping] = useState<boolean>(false);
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
  const [qaMode, setQaMode] = useState<QaMode>("single");
  const [qaTurns, setQaTurns] = useState<QaConversationTurn[]>([]);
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
  const summaryAbortRef = useRef<AbortController | null>(null);
  const singleQaAbortRef = useRef<AbortController | null>(null);
  const qaModeRef = useRef<QaMode>(qaMode);
  qaModeRef.current = qaMode;
  const qaTurnsRef = useRef<QaConversationTurn[]>(qaTurns);
  qaTurnsRef.current = qaTurns;
  const qaRequestSeqRef = useRef<number>(0);
  const autoNamingResolvedRef = useRef<Map<string, { title?: string; done: boolean }>>(new Map());

  const resetWorkspaceState = useCallback((resetOpts?: { clearQa?: boolean }) => {
    setCurrentMeetingId(null);
    setMeetingTitle(formatDefaultMeetingTitle());
    setIsRunning(false);
    setIsSummarizing(false);
    setTurns([]);
    setSpeakers([]);
    setSummaries({ final: null, incremental: null });
    setActiveSummaryTab("final");
    setStreamingSummaryText("");
    setSummaryProgress("");
    if (resetOpts?.clearQa !== false) {
      qaRequestSeqRef.current += 1;
      setQaTurns([]);
      setQaQuestion("");
      setQaAnswer("");
      setQaLoading(false);
    }
    setSaveBanner(null);
    setPipelineError("");
    setMeters(DEFAULT_METERS);
  }, []);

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

      const isSwitchingMeeting = currentMeetingIdRef.current !== meetingId;
      if (isSwitchingMeeting) {
        singleQaAbortRef.current?.abort();
        singleQaAbortRef.current = null;
        qaRequestSeqRef.current += 1;
        setQaTurns([]);
        setQaQuestion("");
        setQaAnswer("");
        setQaLoading(false);
      }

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
      return data;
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
      if (msg.topic === "meeting.title_updated") {
        const updatedId = msg.payload.meeting_id;
        const nextTitle = msg.payload.title;
        autoNamingResolvedRef.current.set(updatedId, { title: nextTitle, done: true });
        if (currentMeetingIdRef.current === updatedId) {
          setMeetingTitle(nextTitle);
        }
        setSaveBanner((prev) =>
          prev && prev.meetingId === updatedId
            ? { ...prev, title: nextTitle, autoNaming: false }
            : prev,
        );
        setHistoryList((prev) =>
          prev.some((item) => item.meeting_id === updatedId)
            ? prev.map((item) =>
                item.meeting_id === updatedId ? { ...item, title: nextTitle } : item,
              )
            : prev,
        );
        return;
      }

      if (msg.topic === "meeting.auto_naming_finished") {
        const finishedId = msg.payload.meeting_id;
        autoNamingResolvedRef.current.set(finishedId, { done: true });
        setSaveBanner((prev) =>
          prev && prev.meetingId === finishedId ? { ...prev, autoNaming: false } : prev,
        );
        return;
      }

      const activeId = currentMeetingIdRef.current;
      if (!("meeting_id" in msg.payload)) return;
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

  useEffect(() => {
    if (!saveBanner?.autoNaming) return;
    const targetMeetingId = saveBanner.meetingId;
    const initialTitle = saveBanner.title;
    let cancelled = false;
    let attempts = 0;
    const MAX_ATTEMPTS = 10;
    const POLL_INTERVAL_MS = 5000;

    const timer = window.setInterval(async () => {
      if (cancelled) return;
      attempts += 1;
      try {
        const detail = await meetingApi.getDetail(targetMeetingId);
        if (cancelled) return;
        const latestTitle = detail.meeting?.title || "";
        const titleUpdated =
          Boolean(latestTitle) &&
          latestTitle !== initialTitle &&
          !isDefaultMeetingTitle(latestTitle);
        if (titleUpdated) {
          autoNamingResolvedRef.current.set(targetMeetingId, { title: latestTitle, done: true });
          if (currentMeetingIdRef.current === targetMeetingId) {
            setMeetingTitle(latestTitle);
          }
          setSaveBanner((prev) =>
            prev && prev.meetingId === targetMeetingId
              ? { ...prev, title: latestTitle, autoNaming: false }
              : prev,
          );
          refreshHistoryList().catch(() => {});
          window.clearInterval(timer);
          return;
        }
      } catch {
        // Ignore transient polling errors; timeout below guarantees UI recovery.
      }
      if (attempts >= MAX_ATTEMPTS) {
        autoNamingResolvedRef.current.set(targetMeetingId, { done: true });
        setSaveBanner((prev) =>
          prev && prev.meetingId === targetMeetingId ? { ...prev, autoNaming: false } : prev,
        );
        window.clearInterval(timer);
      }
    }, POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [saveBanner?.autoNaming, saveBanner?.meetingId, saveBanner?.title, refreshHistoryList]);

  const toggleListening = useCallback(async () => {
    if (!isRunning) {
      const effectiveTitle = isDefaultMeetingTitle(meetingTitle)
        ? formatDefaultMeetingTitle()
        : meetingTitle.trim();
      const res = await meetingApi.start(effectiveTitle);
      autoNamingResolvedRef.current.delete(res.meeting.meeting_id);
      setCurrentMeetingId(res.meeting.meeting_id);
      setMeetingTitle(res.meeting.title);
      setTurns([]);
      setSpeakers([]);
      setSummaries({ final: null, incremental: null });
      setActiveSummaryTab("final");
      setStreamingSummaryText("");
      setSummaryProgress("");
      setPipelineError("");
      qaRequestSeqRef.current += 1;
      singleQaAbortRef.current?.abort();
      singleQaAbortRef.current = null;
      setQaTurns([]);
      setQaQuestion("");
      setQaAnswer("");
      setQaLoading(false);
      setSaveBanner(null);
      setAudioDevices(res.audio_devices || {});
      setIsRunning(true);
      await refreshHistoryList();
      return;
    }

    let stopRes;
    if (currentMeetingId) {
      autoNamingResolvedRef.current.delete(currentMeetingId);
    }
    setIsStopping(true);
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
    } finally {
      setIsStopping(false);
    }
    setIsRunning(false);
    setMeters(DEFAULT_METERS);
    const loadedDetail = await loadMeeting(stopRes.meeting.meeting_id);
    await refreshHistoryList();
    const incCnt = stopRes.incremental_summary_count ?? 0;
    const finCnt = stopRes.final_summary_count ?? 0;
    const turnCnt = stopRes.turn_count ?? turns.length;
    const resolved = autoNamingResolvedRef.current.get(stopRes.meeting.meeting_id);
    const latestTitle = loadedDetail.meeting?.title || stopRes.meeting.title;
    const loadedTitleChanged =
      latestTitle !== stopRes.meeting.title && !isDefaultMeetingTitle(latestTitle);
    const effectiveTitle = resolved?.title || latestTitle;
    const stillAutoNaming =
      Boolean(stopRes.auto_naming_scheduled) && !resolved?.done && !loadedTitleChanged;
    setSaveBanner({
      meetingId: stopRes.meeting.meeting_id,
      title: effectiveTitle,
      turnCount: turnCnt,
      incCount: incCnt,
      finCount: finCnt,
      autoNaming: stillAutoNaming,
    });
  }, [currentMeetingId, isRunning, loadMeeting, meetingTitle, refreshHistoryList, turns.length]);

  const commitTitleChange = useCallback(
    async (nextTitle: string) => {
      const trimmed = nextTitle.trim();
      if (!currentMeetingId || !trimmed) return;
      try {
        await meetingApi.updateTitle(currentMeetingId, trimmed);
        autoNamingResolvedRef.current.set(currentMeetingId, { title: trimmed, done: true });
        setSaveBanner((prev) =>
          prev && prev.meetingId === currentMeetingId
            ? { ...prev, title: trimmed, autoNaming: false }
            : prev,
        );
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
      autoNamingResolvedRef.current.set(meetingId, { title: updatedTitle, done: true });
      if (currentMeetingIdRef.current === meetingId) {
        setMeetingTitle(updatedTitle);
      }
      setSaveBanner((prev) =>
        prev && prev.meetingId === meetingId
          ? { ...prev, title: updatedTitle, autoNaming: false }
          : prev,
      );
      await refreshHistoryList();
      return res.meeting;
    },
    [refreshHistoryList],
  );

  const cleanupDeletedMeetings = useCallback(
    (deletedIds: Set<string>) => {
      if (currentMeetingIdRef.current && deletedIds.has(currentMeetingIdRef.current)) {
        summaryAbortRef.current?.abort();
        summaryAbortRef.current = null;
        singleQaAbortRef.current?.abort();
        singleQaAbortRef.current = null;
        resetWorkspaceState({ clearQa: true });
      }
      setSaveBanner((prev) => (prev && deletedIds.has(prev.meetingId) ? null : prev));
    },
    [resetWorkspaceState],
  );

  const deleteMeeting = useCallback(
    async (meetingId: string) => {
      await meetingApi.deleteMeeting(meetingId);
      cleanupDeletedMeetings(new Set([meetingId]));
      await refreshHistoryList();
    },
    [cleanupDeletedMeetings, refreshHistoryList],
  );

  const deleteMeetings = useCallback(
    async (meetingIds: string[]) => {
      const uniqueIds = Array.from(new Set(meetingIds.filter(Boolean)));
      if (uniqueIds.length === 0) {
        return { deletedIds: [] as string[], failedCount: 0 };
      }
      const results = await Promise.allSettled(
        uniqueIds.map((id) => meetingApi.deleteMeeting(id).then(() => id)),
      );
      const deletedIds = results
        .filter((r): r is PromiseFulfilledResult<string> => r.status === "fulfilled")
        .map((r) => r.value);
      const failedCount = uniqueIds.length - deletedIds.length;
      if (deletedIds.length > 0) {
        cleanupDeletedMeetings(new Set(deletedIds));
        await refreshHistoryList();
      }
      return { deletedIds, failedCount };
    },
    [cleanupDeletedMeetings, refreshHistoryList],
  );

  const closeCurrentMeeting = useCallback(
    (closeOpts?: { preserveQa?: boolean }) => {
      if (isRunning) {
        return false;
      }
      summaryAbortRef.current?.abort();
      summaryAbortRef.current = null;
      const clearQa = !closeOpts?.preserveQa;
      if (clearQa) {
        singleQaAbortRef.current?.abort();
        singleQaAbortRef.current = null;
      }
      resetWorkspaceState({ clearQa });
      return true;
    },
    [isRunning, resetWorkspaceState],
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
      summaryAbortRef.current?.abort();
      const controller = new AbortController();
      summaryAbortRef.current = controller;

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
          controller.signal,
        );
      } catch (err) {
        if (controller.signal.aborted) {
          return;
        }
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
        if (summaryAbortRef.current === controller) {
          summaryAbortRef.current = null;
        }
        setIsSummarizing(false);
        setStreamingSummaryText("");
        if (!controller.signal.aborted) {
          refreshHistoryList().catch(() => {});
        }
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
        mode?: QaMode;
      },
    ) => {
      const q = question.trim();
      const mergedMeetingIds = options?.mergedMeetingIds;
      const useMerged = Boolean(mergedMeetingIds && mergedMeetingIds.length > 0);
      if (!q || (!useMerged && !currentMeetingId)) return;

      const effectiveMode: QaMode = options?.mode ?? qaModeRef.current;
      const scopeKey = useMerged
        ? `merged:${[...(mergedMeetingIds || [])].sort().join(",")}`
        : `single:${currentMeetingId}`;
      const priorTurns =
        effectiveMode === "followup"
          ? qaTurnsRef.current.filter((t) => !t.scopeKey || t.scopeKey === scopeKey)
          : [];
      const historyPayload: QaHistoryMessage[] =
        effectiveMode === "followup"
          ? priorTurns
              .filter((t) => t.status === "done" && Boolean(t.answer.trim()))
              .flatMap((t) => [
                { role: "user" as const, content: t.question },
                { role: "assistant" as const, content: t.answer },
              ])
          : [];

      const sourceLabel = useMerged
        ? "跨会议合并"
        : options?.singleSourceKind === "final"
          ? "完整纪要"
          : options?.singleSourceKind === "incremental"
            ? "增量纪要"
            : "逐字稿";

      const turnId = `qa_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      const newTurn: QaConversationTurn = {
        id: turnId,
        question: q,
        answer: "思考中...",
        status: "streaming",
        sourceLabel,
        scopeKey,
      };
      const nextTurns = effectiveMode === "followup" ? [...priorTurns, newTurn] : [newTurn];

      qaRequestSeqRef.current += 1;
      const reqSeq = qaRequestSeqRef.current;

      setQaLoading(true);
      setQaTurns(nextTurns);
      setQaQuestion(q);
      setQaAnswer("思考中...");

      const updateActiveTurn = (patch: Partial<QaConversationTurn>) => {
        if (qaRequestSeqRef.current !== reqSeq) return;
        setQaTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, ...patch } : t)));
      };

      let collected = "";
      let streamError = "";
      let singleController: AbortController | null = null;
      if (!useMerged) {
        singleQaAbortRef.current?.abort();
        singleController = new AbortController();
        singleQaAbortRef.current = singleController;
      }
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
              history: historyPayload,
            }
          : {
              question: q,
              source_kind: options?.singleSourceKind || "turns",
              history: historyPayload,
            };
        await streamSseEvents<QaStreamEvent>(
          endpoint,
          payloadBody,
          (payload) => {
            if (qaRequestSeqRef.current !== reqSeq) return;
            if (payload.delta) {
              collected += payload.delta;
              setQaAnswer(collected);
              updateActiveTurn({ answer: collected, status: "streaming" });
            } else if (payload.error) {
              streamError = payload.error;
              const errMsg = `追问失败: ${payload.error}`;
              setQaAnswer(errMsg);
              updateActiveTurn({ answer: errMsg, status: "error" });
            }
          },
          singleController?.signal,
        );
        if (qaRequestSeqRef.current === reqSeq && !streamError) {
          const finalText = collected || "未返回有效回答。";
          setQaAnswer(finalText);
          updateActiveTurn({
            answer: finalText,
            status: collected ? "done" : "error",
          });
        }
      } catch (err) {
        if (singleController?.signal.aborted || qaRequestSeqRef.current !== reqSeq) {
          return;
        }
        const errMsg = `追问失败: ${(err as Error).message}`;
        setQaAnswer(errMsg);
        updateActiveTurn({ answer: errMsg, status: "error" });
      } finally {
        if (singleController && singleQaAbortRef.current === singleController) {
          singleQaAbortRef.current = null;
        }
        if (qaRequestSeqRef.current === reqSeq) {
          setQaLoading(false);
        }
      }
    },
    [currentMeetingId],
  );

  const clearQaAnswer = useCallback(() => {
    qaRequestSeqRef.current += 1;
    singleQaAbortRef.current?.abort();
    singleQaAbortRef.current = null;
    setQaTurns([]);
    setQaQuestion("");
    setQaAnswer("");
    setQaLoading(false);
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
    isStopping,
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
    qaMode,
    setQaMode,
    qaTurns,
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
    closeCurrentMeeting,
    renameMeeting,
    deleteMeeting,
    deleteMeetings,
    importMeetings,
    toggleListening,
    runSummary,
    askQuestion,
  };
}
