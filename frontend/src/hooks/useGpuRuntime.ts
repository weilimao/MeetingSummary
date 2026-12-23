import { useCallback, useEffect, useRef, useState } from "react";
import { configApi } from "../api/configApi";
import type { DownloadProgressInfo, GpuRuntimeStatus } from "../types/config";

interface UseGpuRuntimeOptions {
  onRuntimeChanged?: () => Promise<void>;
}

export function useGpuRuntime(options: UseGpuRuntimeOptions = {}) {
  const { onRuntimeChanged } = options;
  const [status, setStatus] = useState<GpuRuntimeStatus | null>(null);
  const [installing, setInstalling] = useState(false);
  const [progress, setProgress] = useState<DownloadProgressInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const pollTimerRef = useRef<number | null>(null);
  const pollBusyRef = useRef(false);
  const onChangedRef = useRef(onRuntimeChanged);
  onChangedRef.current = onRuntimeChanged;

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    pollBusyRef.current = false;
  }, []);

  const startPolling = useCallback(() => {
    stopPolling();
    pollTimerRef.current = window.setInterval(async () => {
      if (pollBusyRef.current) return;
      pollBusyRef.current = true;
      try {
        const st = await configApi.getGpuRuntimeStatus();
        setStatus(st);
        setProgress(st.progress || null);
        if (!st.installing) {
          stopPolling();
          setInstalling(false);
          await onChangedRef.current?.();
        }
      } catch {
        stopPolling();
        setInstalling(false);
      } finally {
        pollBusyRef.current = false;
      }
    }, 800);
  }, [stopPolling]);

  const refreshStatus = useCallback(async () => {
    const st = await configApi.getGpuRuntimeStatus();
    setStatus(st);
    setInstalling(Boolean(st.installing));
    setProgress(st.progress || null);
    if (st.installing && pollTimerRef.current === null) {
      startPolling();
    }
    return st;
  }, [startPolling]);

  useEffect(() => {
    return () => stopPolling();
  }, [stopPolling]);

  const updateLocation = useCallback(
    async (payload: { runtime_dir: string; reset_to_default?: boolean }) => {
      setBusy(true);
      try {
        const st = await configApi.updateGpuRuntimeLocation(payload);
        setStatus(st);
        await onChangedRef.current?.();
        return st;
      } finally {
        setBusy(false);
      }
    },
    [],
  );

  const startInstall = useCallback(
    async (payload: {
      mirror: "cn" | "official";
      download_models: boolean;
      runtime_dir?: string;
    }) => {
      setBusy(true);
      try {
        const res = await configApi.installGpuRuntime(payload);
        setInstalling(true);
        setProgress(res.progress || null);
        startPolling();
        return res;
      } finally {
        setBusy(false);
      }
    },
    [startPolling],
  );

  const cancelInstall = useCallback(async () => {
    setBusy(true);
    try {
      const res = await configApi.cancelGpuRuntimeInstall();
      await refreshStatus();
      return res;
    } finally {
      setBusy(false);
    }
  }, [refreshStatus]);

  const uninstall = useCallback(async () => {
    setBusy(true);
    try {
      const res = await configApi.uninstallGpuRuntime();
      stopPolling();
      setInstalling(false);
      setProgress(null);
      await refreshStatus();
      await onChangedRef.current?.();
      return res;
    } finally {
      setBusy(false);
    }
  }, [refreshStatus, stopPolling]);

  return {
    status,
    installing,
    progress,
    busy,
    refreshStatus,
    updateLocation,
    startInstall,
    cancelInstall,
    uninstall,
  };
}
