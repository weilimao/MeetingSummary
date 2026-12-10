import { useCallback, useEffect, useRef, useState } from "react";
import { quickAnswerApi, type QuickAnswerStyle } from "../api/quickAnswerApi";
import { subscribeEvents } from "../api/wsClient";
import type { QuickAnswerTranscriptPayload } from "../types/events";
import type { SingleQaSourceKind } from "../types/meeting";

export interface QuickAnswerCardItem {
  id: string;
  question: string;
  answer: string;
  loading: boolean;
  error?: string;
  createdAt: string;
  usedMeetingContext: boolean;
  roleLabel?: string;
}

interface UseQuickAnswerOptions {
  currentMeetingId: string | null;
  roleName?: string;
  rolePrompt?: string;
}

export function useQuickAnswer({
  currentMeetingId,
  roleName = "",
  rolePrompt = "",
}: UseQuickAnswerOptions) {
  const [listening, setListening] = useState(false);
  const [switchingListen, setSwitchingListen] = useState(false);
  const [mode, setMode] = useState<string | null>(null);
  const [remoteRms, setRemoteRms] = useState(0);
  const [threshold, setThreshold] = useState(0.002);
  const [error, setError] = useState("");

  const [autoAnswer, setAutoAnswer] = useState(true);
  const [includeMeetingContext, setIncludeMeetingContext] = useState(false);
  const [contextSourceKind, setContextSourceKind] = useState<SingleQaSourceKind>("turns");
  const [responseStyle, setResponseStyle] = useState<QuickAnswerStyle>("concise");

  const [transcripts, setTranscripts] = useState<QuickAnswerTranscriptPayload[]>([]);
  const [qaCards, setQaCards] = useState<QuickAnswerCardItem[]>([]);

  const autoAnswerRef = useRef(autoAnswer);
  autoAnswerRef.current = autoAnswer;
  const includeContextRef = useRef(includeMeetingContext);
  includeContextRef.current = includeMeetingContext;
  const contextSourceRef = useRef(contextSourceKind);
  contextSourceRef.current = contextSourceKind;
  const styleRef = useRef(responseStyle);
  styleRef.current = responseStyle;
  const meetingIdRef = useRef(currentMeetingId);
  meetingIdRef.current = currentMeetingId;
  const roleNameRef = useRef(roleName);
  roleNameRef.current = roleName;
  const rolePromptRef = useRef(rolePrompt);
  rolePromptRef.current = rolePrompt;
  const qaCardsRef = useRef(qaCards);
  qaCardsRef.current = qaCards;

  const activeAbortRef = useRef<AbortController | null>(null);
  const activeCardIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!currentMeetingId && includeMeetingContext) {
      setIncludeMeetingContext(false);
    }
  }, [currentMeetingId, includeMeetingContext]);

  const runQuickAnswer = useCallback(
    async (rawQuestion: string, replaceCardId?: string) => {
      const trimmed = rawQuestion.trim();
      if (!trimmed) return;

      activeAbortRef.current?.abort();
      const controller = new AbortController();
      activeAbortRef.current = controller;

      const activeMeetingId = meetingIdRef.current;
      const useContext = Boolean(includeContextRef.current && activeMeetingId);
      const curRoleName = roleNameRef.current.trim();
      const curRolePrompt = rolePromptRef.current.trim();
      const roleLabel = curRoleName || (curRolePrompt ? "自定义角色" : "");
      const nowIso = new Date().toISOString();
      const shouldReplace = Boolean(
        replaceCardId && qaCardsRef.current.some((item) => item.id === replaceCardId),
      );
      const cardId =
        shouldReplace && replaceCardId
          ? replaceCardId
          : `qa_card_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      activeCardIdRef.current = cardId;

      setQaCards((prev) => {
        if (shouldReplace) {
          return prev.map((item) =>
            item.id === cardId
              ? {
                  ...item,
                  question: trimmed,
                  answer: "",
                  error: undefined,
                  loading: true,
                  createdAt: nowIso,
                  usedMeetingContext: useContext,
                  roleLabel,
                }
              : item.loading
                ? { ...item, loading: false }
                : item,
          );
        }
        return [
          {
            id: cardId,
            question: trimmed,
            answer: "",
            loading: true,
            createdAt: nowIso,
            usedMeetingContext: useContext,
            roleLabel,
          },
          ...prev.map((item) => (item.loading ? { ...item, loading: false } : item)),
        ];
      });

      let collected = "";
      try {
        await quickAnswerApi.streamAnswer(
          {
            question: trimmed,
            meeting_id: useContext ? activeMeetingId : null,
            include_meeting_context: useContext,
            source_kind: contextSourceRef.current,
            response_style: styleRef.current,
            role_name: curRoleName,
            role_prompt: curRolePrompt,
          },
          (evt) => {
            if (evt.delta) {
              collected += evt.delta;
              setQaCards((prev) =>
                prev.map((c) => (c.id === cardId ? { ...c, answer: collected, error: undefined } : c)),
              );
            } else if (evt.error) {
              setQaCards((prev) =>
                prev.map((c) =>
                  c.id === cardId ? { ...c, loading: false, error: evt.error } : c,
                ),
              );
            }
          },
          controller.signal,
        );
        setQaCards((prev) =>
          prev.map((c) => (c.id === cardId ? { ...c, loading: false } : c)),
        );
      } catch (err) {
        if (controller.signal.aborted) {
          setQaCards((prev) =>
            prev.map((c) => (c.id === cardId ? { ...c, loading: false } : c)),
          );
          return;
        }
        const msg = (err as Error).message || "AI 快速回答调用失败";
        setQaCards((prev) =>
          prev.map((c) => (c.id === cardId ? { ...c, loading: false, error: msg } : c)),
        );
      } finally {
        if (activeAbortRef.current === controller) {
          activeAbortRef.current = null;
          activeCardIdRef.current = null;
        }
      }
    },
    [],
  );

  const askQuickAnswer = useCallback(
    (rawQuestion: string) => runQuickAnswer(rawQuestion),
    [runQuickAnswer],
  );

  const retryQuickAnswer = useCallback(
    async (cardId: string) => {
      const target = qaCardsRef.current.find((c) => c.id === cardId);
      if (!target) return;
      await runQuickAnswer(target.question, cardId);
    },
    [runQuickAnswer],
  );

  const removeCard = useCallback((cardId: string) => {
    if (activeCardIdRef.current === cardId) {
      activeAbortRef.current?.abort();
      activeAbortRef.current = null;
      activeCardIdRef.current = null;
    }
    setQaCards((prev) => prev.filter((c) => c.id !== cardId));
  }, []);

  useEffect(() => {
    quickAnswerApi
      .getStatus()
      .then((st) => {
        setListening(Boolean(st.listening));
        setMode(st.mode || null);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const unsubscribe = subscribeEvents((msg) => {
      if (msg.topic === "quick_answer.status") {
        setListening(Boolean(msg.payload.listening));
        setMode(msg.payload.mode || null);
        if (!msg.payload.listening) {
          setRemoteRms(0);
        }
        if (msg.payload.error) {
          setError(msg.payload.error);
        }
      } else if (msg.topic === "quick_answer.level") {
        setRemoteRms(msg.payload.remote_rms || 0);
        if (msg.payload.threshold) {
          setThreshold(msg.payload.threshold);
        }
      } else if (msg.topic === "quick_answer.transcript") {
        const item = msg.payload;
        setTranscripts((prev) => [item, ...prev].slice(0, 100));
        if (autoAnswerRef.current && item.text.trim()) {
          askQuickAnswer(item.text).catch(() => {});
        }
      }
    });
    return () => {
      unsubscribe();
      activeAbortRef.current?.abort();
    };
  }, [askQuickAnswer]);

  const toggleListening = useCallback(async () => {
    setSwitchingListen(true);
    setError("");
    try {
      if (!listening) {
        const res = await quickAnswerApi.startListening();
        setListening(Boolean(res.listening));
        setMode(res.mode || null);
      } else {
        const res = await quickAnswerApi.stopListening();
        setListening(Boolean(res.listening));
        setMode(res.mode || null);
        setRemoteRms(0);
      }
    } catch (err) {
      const msg = (err as Error).message || "切换远程监听失败";
      setError(msg);
      throw err;
    } finally {
      setSwitchingListen(false);
    }
  }, [listening]);

  const clearAll = useCallback(() => {
    activeAbortRef.current?.abort();
    activeAbortRef.current = null;
    activeCardIdRef.current = null;
    setTranscripts([]);
    setQaCards([]);
    setError("");
  }, []);

  return {
    listening,
    switchingListen,
    mode,
    remoteRms,
    threshold,
    error,
    setError,
    autoAnswer,
    setAutoAnswer,
    includeMeetingContext,
    setIncludeMeetingContext,
    contextSourceKind,
    setContextSourceKind,
    responseStyle,
    setResponseStyle,
    transcripts,
    qaCards,
    toggleListening,
    askQuickAnswer,
    retryQuickAnswer,
    removeCard,
    clearAll,
  };
}
