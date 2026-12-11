/**
 * Helpers for reading local audio files and normalizing browser-only formats
 * (such as .m4a, .aac, .webm, .opus) into lightweight 16kHz mono PCM16 WAV bytes.
 */

const BACKEND_DIRECT_EXTS = new Set([".wav", ".mp3", ".flac", ".ogg", ".aiff", ".aif"]);
const MAX_UPLOAD_BYTES = 20 * 1024 * 1024;
const TARGET_SAMPLE_RATE = 16000;
const MAX_IMPORT_SECONDS = 60;

function getFileExt(filename: string): string {
  const idx = filename.lastIndexOf(".");
  return idx >= 0 ? filename.slice(idx).toLowerCase() : "";
}

export function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  const chunkSize = 0x8000;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunkSize) {
    const slice = bytes.subarray(i, Math.min(i + chunkSize, bytes.length));
    binary += String.fromCharCode(...slice);
  }
  return btoa(binary);
}

function encodeMonoPcm16Wav(samples: Float32Array, sampleRate: number): ArrayBuffer {
  const frameCount = samples.length;
  const dataBytes = frameCount * 2;
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeAscii = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) {
      view.setUint8(offset + i, text.charCodeAt(i));
    }
  };

  writeAscii(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeAscii(36, "data");
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (let i = 0; i < frameCount; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return buffer;
}

async function transcodeTo16kMonoWav(arrayBuffer: ArrayBuffer, filename: string): Promise<{
  filename: string;
  buffer: ArrayBuffer;
}> {
  const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!AudioCtx || typeof OfflineAudioContext === "undefined") {
    throw new Error(`当前运行环境不支持解码 ${filename}，请转换为 WAV 或 MP3 后导入。`);
  }

  const ctx = new AudioCtx();
  let decoded: AudioBuffer;
  try {
    decoded = await ctx.decodeAudioData(arrayBuffer.slice(0));
  } catch {
    throw new Error(`无法解码音频文件「${filename}」，请确认文件未损坏或转为 WAV/MP3 后重试。`);
  } finally {
    await ctx.close().catch(() => {});
  }

  const cappedSeconds = Math.min(decoded.duration, MAX_IMPORT_SECONDS);
  const outFrames = Math.max(1, Math.ceil(cappedSeconds * TARGET_SAMPLE_RATE));
  const offline = new OfflineAudioContext(1, outFrames, TARGET_SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start(0, 0, cappedSeconds);
  const rendered = await offline.startRendering();
  const mono = rendered.getChannelData(0);

  const baseName = filename.replace(/\.[^.]+$/, "") || "voiceprint";
  return {
    filename: `${baseName}.wav`,
    buffer: encodeMonoPcm16Wav(mono, TARGET_SAMPLE_RATE),
  };
}

export async function prepareVoiceprintAudioPayload(file: File): Promise<{
  filename: string;
  audioBase64: string;
}> {
  if (file.size <= 0) {
    throw new Error("所选音频文件为空。");
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    throw new Error("音频文件过大（最大支持 20 MB），请截取 1 分钟以内录音后导入。");
  }

  const rawBuffer = await file.arrayBuffer();
  const ext = getFileExt(file.name);
  if (BACKEND_DIRECT_EXTS.has(ext)) {
    return {
      filename: file.name,
      audioBase64: arrayBufferToBase64(rawBuffer),
    };
  }

  const transcoded = await transcodeTo16kMonoWav(rawBuffer, file.name);
  return {
    filename: transcoded.filename,
    audioBase64: arrayBufferToBase64(transcoded.buffer),
  };
}
