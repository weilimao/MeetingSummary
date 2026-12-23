import { useCallback, useEffect, useRef, useState } from "react";

export interface TurnAudioPlayerState {
  activeTurnId: string | null;
  isPlaying: boolean;
  isLoading: boolean;
  errorTurnId: string | null;
  currentTime: number;
  duration: number;
  progress: number;
  togglePlay: (meetingId: string, turnId: string) => void;
  stop: () => void;
}

export function buildTurnAudioUrl(meetingId: string, turnId: string): string {
  return `/api/meetings/${encodeURIComponent(meetingId)}/turns/${encodeURIComponent(turnId)}/audio`;
}

export function useTurnAudioPlayer(meetingKey: string): TurnAudioPlayerState {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const activeTurnIdRef = useRef<string | null>(null);
  const [activeTurnId, setActiveTurnId] = useState<string | null>(null);
  const [isPlaying, setIsPlaying] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorTurnId, setErrorTurnId] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState<number>(0);
  const [duration, setDuration] = useState<number>(0);

  activeTurnIdRef.current = activeTurnId;

  const stop = useCallback(() => {
    const audio = audioRef.current;
    if (audio) {
      audio.pause();
      audio.removeAttribute("src");
      try {
        audio.load();
      } catch {
        // Ignore jsdom / browser load stubs.
      }
    }
    setActiveTurnId(null);
    setIsPlaying(false);
    setIsLoading(false);
    setErrorTurnId(null);
    setCurrentTime(0);
    setDuration(0);
  }, []);

  const ensureAudioElement = useCallback(() => {
    if (audioRef.current) return audioRef.current;
    const audio = new Audio();
    audio.preload = "none";

    audio.addEventListener("loadedmetadata", () => {
      const dur = Number.isFinite(audio.duration) ? audio.duration : 0;
      setDuration(dur);
    });
    audio.addEventListener("timeupdate", () => {
      setCurrentTime(audio.currentTime || 0);
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
        setDuration(audio.duration);
      }
    });
    audio.addEventListener("playing", () => {
      setIsLoading(false);
      setIsPlaying(true);
      setErrorTurnId(null);
    });
    audio.addEventListener("pause", () => {
      setIsPlaying(false);
      setIsLoading(false);
    });
    audio.addEventListener("waiting", () => {
      if (activeTurnIdRef.current) {
        setIsLoading(true);
      }
    });
    audio.addEventListener("ended", () => {
      setIsPlaying(false);
      setIsLoading(false);
      setCurrentTime(0);
      setActiveTurnId(null);
    });
    audio.addEventListener("error", () => {
      const failedId = activeTurnIdRef.current;
      setIsPlaying(false);
      setIsLoading(false);
      if (failedId) {
        setErrorTurnId(failedId);
      }
    });

    audioRef.current = audio;
    return audio;
  }, []);

  const togglePlay = useCallback(
    (meetingId: string, turnId: string) => {
      const audio = ensureAudioElement();
      const targetUrl = buildTurnAudioUrl(meetingId, turnId);

      if (activeTurnIdRef.current === turnId && !errorTurnId) {
        if (!audio.paused) {
          audio.pause();
          return;
        }
        setIsLoading(true);
        Promise.resolve(audio.play()).catch(() => {
          setIsLoading(false);
          setIsPlaying(false);
          setErrorTurnId(turnId);
        });
        return;
      }

      audio.pause();
      setActiveTurnId(turnId);
      setErrorTurnId(null);
      setCurrentTime(0);
      setDuration(0);
      setIsLoading(true);
      setIsPlaying(false);
      audio.src = targetUrl;

      Promise.resolve(audio.play()).catch(() => {
        setIsLoading(false);
        setIsPlaying(false);
        setErrorTurnId(turnId);
      });
    },
    [ensureAudioElement, errorTurnId],
  );

  useEffect(() => {
    stop();
  }, [meetingKey, stop]);

  useEffect(() => {
    return () => {
      stop();
      audioRef.current = null;
    };
  }, [stop]);

  const progress =
    duration > 0 ? Math.min(100, Math.max(0, (currentTime / duration) * 100)) : 0;

  return {
    activeTurnId,
    isPlaying,
    isLoading,
    errorTurnId,
    currentTime,
    duration,
    progress,
    togglePlay,
    stop,
  };
}
