export async function streamSseEvents<T>(
  url: string,
  body: unknown,
  onEvent: (payload: T) => void,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(typeof err.detail === "string" && err.detail ? err.detail : resp.statusText);
  }
  if (!resp.body) {
    throw new Error("SSE response body is empty");
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line.startsWith("data:")) continue;
      onEvent(JSON.parse(line.slice(5).trim()) as T);
    }
  }

  const tail = buffer.trim();
  if (tail.startsWith("data:")) {
    onEvent(JSON.parse(tail.slice(5).trim()) as T);
  }
}
