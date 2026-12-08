import type { WsDomainEvent } from "../types/events";

export function subscribeEvents(onEvent: (evt: WsDomainEvent) => void): () => void {
  let disposed = false;
  let ws: WebSocket | null = null;
  let reconnectTimer: number | null = null;

  const connect = () => {
    if (disposed) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${proto}//${window.location.host}/ws/events`);
    ws = socket;

    socket.onmessage = (raw) => {
      try {
        const parsed = JSON.parse(String(raw.data)) as WsDomainEvent;
        onEvent(parsed);
      } catch {
        // Ignore malformed WebSocket payloads.
      }
    };

    socket.onclose = () => {
      if (!disposed) {
        reconnectTimer = window.setTimeout(connect, 3000);
      }
    };
  };

  connect();

  return () => {
    disposed = true;
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
    }
    if (ws) {
      ws.onclose = null;
      ws.close();
    }
  };
}
