import { useCallback, useEffect, useState } from "react";
import type { DesktopWindowBridge, DesktopWindowState } from "../desktop/desktopWindowBridge";

export function useFloatingMode(bridge: DesktopWindowBridge) {
  const [floating, setFloating] = useState(false);
  const [captureExcluded, setCaptureExcluded] = useState(false);
  const [captureSupported, setCaptureSupported] = useState(false);
  const [switching, setSwitching] = useState(false);

  const applyState = useCallback((st: DesktopWindowState) => {
    setFloating(st.mode === "floating");
    setCaptureExcluded(Boolean(st.capture_excluded));
    setCaptureSupported(Boolean(st.capture_supported));
  }, []);

  useEffect(() => {
    if (!bridge.available) return;
    let cancelled = false;
    bridge
      .getState()
      .then((st) => {
        if (!cancelled) {
          applyState(st);
        }
      })
      .catch(() => {
        // Ignore transient startup check errors; user action will surface errors explicitly
      });
    return () => {
      cancelled = true;
    };
  }, [bridge, applyState]);

  const enterFloating = useCallback(async (): Promise<DesktopWindowState> => {
    setSwitching(true);
    try {
      const st = await bridge.setMode("floating");
      applyState(st);
      return st;
    } finally {
      setSwitching(false);
    }
  }, [bridge, applyState]);

  const exitFloating = useCallback(async (): Promise<DesktopWindowState> => {
    setSwitching(true);
    try {
      const st = await bridge.setMode("normal");
      applyState(st);
      return st;
    } finally {
      setSwitching(false);
    }
  }, [bridge, applyState]);

  return {
    available: bridge.available,
    floating,
    captureExcluded,
    captureSupported,
    switching,
    enterFloating,
    exitFloating,
  };
}
