import type { WsDomainEvent } from "../types/events";

type EventHandler = (evt: WsDomainEvent) => void;

const subscribers = new Set<EventHandler>();
let sharedSocket: WebSocket | null = null;
let reconnectTimer: number | null = null;

function ensureConnected() {
  if (sharedSocket || subscribers.size === 0) return;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${proto}//${window.location.host}/ws/events`);
  sharedSocket = socket;

  socket.onmessage = (raw) => {
    try {
      const parsed = JSON.parse(String(raw.data)) as WsDomainEvent;
      for (const handler of Array.from(subscribers)) {
        handler(parsed);
      }
    } catch {
      // Ignore malformed WebSocket payloads.
    }
  };

  socket.onclose = () => {
    sharedSocket = null;
    if (subscribers.size > 0) {
      reconnectTimer = window.setTimeout(ensureConnected, 3000);
    }
  };
}

function teardownIfUnused() {
  if (subscribers.size > 0) return;
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (sharedSocket) {
    sharedSocket.onclose = null;
    sharedSocket.close();
    sharedSocket = null;
  }
}

export function subscribeEvents(onEvent: EventHandler): () => void {
  subscribers.add(onEvent);
  ensureConnected();

  return () => {
    subscribers.delete(onEvent);
    teardownIfUnused();
  };
}
