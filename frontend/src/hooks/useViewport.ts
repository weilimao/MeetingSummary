import { useEffect, useState } from "react";

export interface ViewportState {
  width: number;
  isDesktopSplit: boolean;
  isCompact: boolean;
}

function readViewport(): ViewportState {
  const width = typeof window !== "undefined" ? window.innerWidth : 1280;
  return {
    width,
    isDesktopSplit: width >= 1024,
    isCompact: width <= 540,
  };
}

export function useViewport(): ViewportState {
  const [viewport, setViewport] = useState<ViewportState>(readViewport);

  useEffect(() => {
    const onResize = () => setViewport(readViewport());
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  return viewport;
}
