import { useCallback, useEffect, useRef, useState } from "react";
import { qaApi } from "../api/qaApi";
import type {
  AudioChannel,
  MergedSourceKind,
  MergedSummaryPreviewResponse,
  PreferSummaryKind,
} from "../types/meeting";

export interface MergedQaContext extends MergedSummaryPreviewResponse {
  meetingIds: string[];
  preferKind: PreferSummaryKind;
  sourceOverrides: Record<string, MergedSourceKind>;
}

export function useMergedAndVoiceQa() {
  const [mergedContext, setMergedContext] = useState<MergedQaContext | null>(null);
  const [preferKind, setPreferKind] = useState<PreferSummaryKind>("auto");
  const [sourceOverrides, setSourceOverrides] = useState<Record<string, MergedSourceKind>>({});
  const [mergedLoading, setMergedLoading] = useState(false);
  const [mergedPreviewOpen, setMergedPreviewOpen] = useState(false);

  const [voiceRecording, setVoiceRecording] = useState(false);
  const [voiceTranscribing, setVoiceTranscribing] = useState(false);
  const [voiceElapsedSec, setVoiceElapsedSec] = useState(0);
  const timerRef = useRef<number | null>(null);

  const stopTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopTimer();
    };
  }, [stopTimer]);

  const loadMergedContext = useCallback(
    async (
      meetingIds: string[],
      nextPrefer?: PreferSummaryKind,
      nextOverrides?: Record<string, MergedSourceKind>,
    ) => {
      const effectivePrefer = nextPrefer ?? preferKind;
      const effectiveOverrides = nextOverrides ?? sourceOverrides;
      setMergedLoading(true);
      try {
        const preview = await qaApi.previewMergedSummaries(
          meetingIds,
          effectivePrefer,
          effectiveOverrides,
        );
        const next: MergedQaContext = {
          ...preview,
          meetingIds: preview.sources.map((s) => s.meeting_id),
          preferKind: effectivePrefer,
          sourceOverrides: effectiveOverrides,
        };
        setMergedContext(next);
        return next;
      } finally {
        setMergedLoading(false);
      }
    },
    [preferKind, sourceOverrides],
  );

  const updateSourceOverride = useCallback(
    async (meetingId: string, kind: MergedSourceKind) => {
      const nextOverrides = { ...sourceOverrides, [meetingId]: kind };
      setSourceOverrides(nextOverrides);
      if (mergedContext && mergedContext.meetingIds.includes(meetingId)) {
        await loadMergedContext(mergedContext.meetingIds, mergedContext.preferKind, nextOverrides);
      }
    },
    [loadMergedContext, mergedContext, sourceOverrides],
  );

  const updatePreferKind = useCallback(
    async (nextPrefer: PreferSummaryKind) => {
      setPreferKind(nextPrefer);
      if (mergedContext) {
        await loadMergedContext(mergedContext.meetingIds, nextPrefer, sourceOverrides);
      }
    },
    [loadMergedContext, mergedContext, sourceOverrides],
  );

  const openMergedPreview = useCallback(
    async (meetingIds?: string[]) => {
      if (meetingIds && meetingIds.length > 0) {
        await loadMergedContext(meetingIds);
      }
      setMergedPreviewOpen(true);
    },
    [loadMergedContext],
  );

  const closeMergedPreview = useCallback(() => {
    setMergedPreviewOpen(false);
  }, []);

  const clearMergedContext = useCallback(() => {
    setMergedContext(null);
    setMergedPreviewOpen(false);
  }, []);

  const startVoiceRecord = useCallback(
    async (channel: AudioChannel = "remote_loopback") => {
      if (voiceRecording || voiceTranscribing) return;
      await qaApi.startVoiceQa(channel);
      setVoiceElapsedSec(0);
      setVoiceRecording(true);
      stopTimer();
      timerRef.current = window.setInterval(() => {
        setVoiceElapsedSec((prev) => prev + 1);
      }, 1000);
    },
    [stopTimer, voiceRecording, voiceTranscribing],
  );

  const stopVoiceRecord = useCallback(async () => {
    stopTimer();
    setVoiceRecording(false);
    setVoiceTranscribing(true);
    try {
      const res = await qaApi.stopVoiceQa();
      return { text: (res.text || "").trim(), emptyReason: res.empty_reason || "" };
    } finally {
      setVoiceTranscribing(false);
      setVoiceElapsedSec(0);
    }
  }, [stopTimer]);

  const cancelVoiceRecord = useCallback(async () => {
    stopTimer();
    setVoiceRecording(false);
    setVoiceElapsedSec(0);
    await qaApi.cancelVoiceQa().catch(() => {});
  }, [stopTimer]);

  return {
    mergedContext,
    preferKind,
    sourceOverrides,
    mergedLoading,
    mergedPreviewOpen,
    loadMergedContext,
    updateSourceOverride,
    updatePreferKind,
    openMergedPreview,
    closeMergedPreview,
    clearMergedContext,
    voiceRecording,
    voiceTranscribing,
    voiceElapsedSec,
    startVoiceRecord,
    stopVoiceRecord,
    cancelVoiceRecord,
  };
}
