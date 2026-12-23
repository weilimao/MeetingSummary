import { useCallback, useEffect, useState } from "react";
import { configApi } from "../api/configApi";
import type {
  AudioBitratePreset,
  TurnAudioCleanupResult,
  TurnAudioStoragePayload,
} from "../types/config";

export interface TurnAudioStorageController {
  data: TurnAudioStoragePayload | null;
  enabled: boolean;
  loading: boolean;
  saving: boolean;
  cleaning: boolean;
  refresh: () => Promise<TurnAudioStoragePayload | null>;
  update: (patch: {
    enable_turn_audio?: boolean;
    audio_bitrate_preset?: AudioBitratePreset;
    audio_retention_days?: number;
  }) => Promise<TurnAudioStoragePayload>;
  cleanup: (payload: {
    older_than_days?: number;
    delete_all?: boolean;
  }) => Promise<TurnAudioCleanupResult>;
}

export function useTurnAudioStorage(): TurnAudioStorageController {
  const [data, setData] = useState<TurnAudioStoragePayload | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [saving, setSaving] = useState<boolean>(false);
  const [cleaning, setCleaning] = useState<boolean>(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const payload = await configApi.getTurnAudioStorage();
      setData(payload);
      return payload;
    } catch {
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const update = useCallback(
    async (patch: {
      enable_turn_audio?: boolean;
      audio_bitrate_preset?: AudioBitratePreset;
      audio_retention_days?: number;
    }) => {
      setSaving(true);
      try {
        const payload = await configApi.updateTurnAudioStorage(patch);
        setData(payload);
        return payload;
      } finally {
        setSaving(false);
      }
    },
    [],
  );

  const cleanup = useCallback(
    async (payload: { older_than_days?: number; delete_all?: boolean }) => {
      setCleaning(true);
      try {
        const res = await configApi.cleanupTurnAudioStorage(payload);
        setData((prev) => (prev ? { ...prev, stats: res.stats } : prev));
        return res;
      } finally {
        setCleaning(false);
      }
    },
    [],
  );

  return {
    data,
    enabled: Boolean(data?.enable_turn_audio),
    loading,
    saving,
    cleaning,
    refresh,
    update,
    cleanup,
  };
}
