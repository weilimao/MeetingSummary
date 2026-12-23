"""Embedded standalone HTTP worker script executed inside the managed GPU Python runtime."""

from __future__ import annotations

from pathlib import Path
import textwrap

from src.shared.gpu_runtime_paths import get_gpu_worker_script_path

WORKER_SCRIPT_VERSION = "1.0.0"

WORKER_SERVER_SOURCE = textwrap.dedent(
    '''\
    """Standalone stdlib HTTP inference worker for FunASR + CAM++ inside managed GPU Python."""

    from __future__ import annotations

    import argparse
    import base64
    import hmac
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import json
    import os
    from pathlib import Path
    import sys
    import threading
    import traceback
    from typing import Any

    WORKER_VERSION = "__WORKER_VERSION__"


    def _resolve_device(preferred: str) -> str:
        if preferred.startswith("cuda"):
            try:
                import torch

                if torch.cuda.is_available():
                    return preferred
            except Exception:
                pass
            return "cpu"
        return preferred or "cpu"


    class _ModelRegistry:
        """Thread-safe lazy loader caching FunASR ASR and CAM++ speaker models."""

        def __init__(self) -> None:
            self._lock = threading.Lock()
            self._asr_model: Any = None
            self._asr_key: tuple[str, str, str] | None = None
            self._speaker_model: Any = None
            self._speaker_key: tuple[str, str] | None = None

        @property
        def asr_loaded(self) -> bool:
            return self._asr_model is not None

        @property
        def speaker_loaded(self) -> bool:
            return self._speaker_model is not None

        def get_asr(self, asr_model: str, punc_model: str, preferred_device: str) -> Any:
            device = _resolve_device(preferred_device)
            key = (asr_model, punc_model, device)
            if self._asr_model is not None and self._asr_key == key:
                return self._asr_model
            with self._lock:
                if self._asr_model is not None and self._asr_key == key:
                    return self._asr_model
                from funasr import AutoModel

                kwargs: dict[str, Any] = {
                    "model": asr_model,
                    "device": device,
                    "disable_update": True,
                }
                if punc_model:
                    kwargs["punc_model"] = punc_model
                self._asr_model = AutoModel(**kwargs)
                self._asr_key = key
                return self._asr_model

        def get_speaker(self, speaker_model: str, preferred_device: str) -> Any:
            device = _resolve_device(preferred_device)
            key = (speaker_model, device)
            if self._speaker_model is not None and self._speaker_key == key:
                return self._speaker_model
            with self._lock:
                if self._speaker_model is not None and self._speaker_key == key:
                    return self._speaker_model
                from funasr import AutoModel

                self._speaker_model = AutoModel(
                    model=speaker_model,
                    device=device,
                    disable_update=True,
                )
                self._speaker_key = key
                return self._speaker_model

        def transcribe(
            self,
            pcm_bytes: bytes,
            sample_rate: int,
            asr_model: str,
            punc_model: str,
            device: str,
            hotwords: str,
        ) -> str:
            import numpy as np

            if not pcm_bytes:
                return ""
            if sample_rate != 16000:
                raise ValueError(f"FunASR requires 16000Hz audio, got {sample_rate}Hz")
            audio = np.frombuffer(pcm_bytes, dtype="<f4").copy().reshape(-1)
            if audio.size == 0:
                return ""
            model = self.get_asr(asr_model, punc_model, device)
            gen_kwargs: dict[str, Any] = {"input": audio, "disable_pbar": True}
            if hotwords.strip():
                gen_kwargs["hotword"] = hotwords.strip()
            with self._lock:
                results = model.generate(**gen_kwargs)
            if not results:
                return ""
            first = results[0]
            if isinstance(first, dict):
                return str(first.get("text", "")).strip()
            return str(first).strip()

        def extract_embedding(
            self,
            pcm_bytes: bytes,
            sample_rate: int,
            speaker_model: str,
            device: str,
        ) -> list[float] | None:
            import numpy as np

            if not pcm_bytes:
                return None
            if sample_rate != 16000:
                raise ValueError(f"CAM++ requires 16000Hz audio, got {sample_rate}Hz")
            audio = np.frombuffer(pcm_bytes, dtype="<f4").copy().reshape(-1)
            if audio.size == 0:
                return None
            model = self.get_speaker(speaker_model, device)
            with self._lock:
                results = model.generate(input=audio, disable_pbar=True)
            if not results or not isinstance(results[0], dict):
                return None
            tensor_emb = results[0].get("spk_embedding")
            if tensor_emb is None:
                return None
            if hasattr(tensor_emb, "detach"):
                vec = tensor_emb.detach().squeeze(0).cpu().numpy()
            else:
                vec = np.asarray(tensor_emb).reshape(-1)
            vec = np.asarray(vec, dtype=np.float32).reshape(-1)
            norm = float(np.linalg.norm(vec))
            if norm <= 1e-12:
                return None
            return (vec / norm).astype(np.float32).tolist()


    def _decode_b64_header(raw: str) -> str:
        if not raw:
            return ""
        try:
            return base64.b64decode(raw.encode("ascii")).decode("utf-8")
        except Exception:
            return ""


    def _make_handler(registry: _ModelRegistry, token: str):
        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self) -> bool:
                if not token:
                    return True
                provided = self.headers.get("X-Worker-Token", "")
                if hmac.compare_digest(provided.strip(), token):
                    return True
                self._send_json(403, {"error": "Forbidden"})
                return False

            def _read_body(self) -> bytes:
                length = int(self.headers.get("Content-Length", "0") or "0")
                if length <= 0:
                    return b""
                return self.rfile.read(length)

            def do_GET(self) -> None:
                if not self._authorized():
                    return
                if self.path == "/health":
                    cuda_ok = False
                    gpu_name = None
                    try:
                        import torch

                        cuda_ok = bool(torch.cuda.is_available())
                        if cuda_ok:
                            gpu_name = torch.cuda.get_device_name(0)
                    except Exception:
                        cuda_ok = False
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "version": WORKER_VERSION,
                            "cuda_available": cuda_ok,
                            "gpu_name": gpu_name,
                            "asr_loaded": registry.asr_loaded,
                            "speaker_loaded": registry.speaker_loaded,
                        },
                    )
                    return
                self._send_json(404, {"error": "Not found"})

            def do_POST(self) -> None:
                if not self._authorized():
                    return
                if self.path == "/shutdown":
                    self._send_json(200, {"ok": True})
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                try:
                    raw = self._read_body()
                    sample_rate = int(self.headers.get("X-Sample-Rate", "16000") or "16000")
                    device = self.headers.get("X-Device", "cuda:0") or "cuda:0"
                    if self.path == "/transcribe":
                        asr_model = _decode_b64_header(self.headers.get("X-Asr-Model-B64", "")) or "paraformer-zh"
                        punc_model = _decode_b64_header(self.headers.get("X-Punc-Model-B64", ""))
                        hotwords = _decode_b64_header(self.headers.get("X-Hotwords-B64", ""))
                        text = registry.transcribe(raw, sample_rate, asr_model, punc_model, device, hotwords)
                        self._send_json(200, {"text": text})
                        return
                    if self.path == "/embed":
                        speaker_model = (
                            _decode_b64_header(self.headers.get("X-Speaker-Model-B64", ""))
                            or "iic/speech_campplus_sv_zh-cn_16k-common"
                        )
                        emb = registry.extract_embedding(raw, sample_rate, speaker_model, device)
                        self._send_json(200, {"embedding": emb})
                        return
                    self._send_json(404, {"error": "Not found"})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception as exc:
                    traceback.print_exc(file=sys.stderr)
                    self._send_json(500, {"error": str(exc)})

        return _Handler


    def _run_precache(asr_model: str, punc_model: str, speaker_model: str) -> int:
        from funasr import AutoModel

        print("[STAGE] 正在后台下载语音识别与标点大模型 (paraformer-zh + ct-punc)...", flush=True)
        kwargs: dict[str, Any] = {
            "model": asr_model,
            "device": "cpu",
            "disable_update": True,
        }
        if punc_model:
            kwargs["punc_model"] = punc_model
        AutoModel(**kwargs)

        print("[STAGE] 正在后台下载独显声纹大模型 (CAM++)...", flush=True)
        AutoModel(
            model=speaker_model,
            device="cpu",
            disable_update=True,
        )

        cache_env = os.environ.get("MODELSCOPE_CACHE", "").strip()
        cache_dir = Path(cache_env) if cache_env else (Path.home() / ".cache" / "modelscope")
        cache_dir.mkdir(parents=True, exist_ok=True)
        marker = cache_dir / "txhy_gpu_models_ready.json"
        marker.write_text(
            json.dumps(
                {
                    "asr_ready": True,
                    "punc_ready": True,
                    "speaker_ready": True,
                    "asr_model": asr_model,
                    "punc_model": punc_model,
                    "speaker_model": speaker_model,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print("[STAGE] 独显大模型权重已全部下载并缓存就绪。", flush=True)
        return 0


    def _main(argv: list[str] | None = None) -> int:
        parser = argparse.ArgumentParser(description="TXHY managed GPU inference worker")
        parser.add_argument("--host", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=0)
        parser.add_argument("--ready-file", default="")
        parser.add_argument("--precache", action="store_true")
        parser.add_argument("--asr-model", default="paraformer-zh")
        parser.add_argument("--punc-model", default="ct-punc")
        parser.add_argument("--speaker-model", default="iic/speech_campplus_sv_zh-cn_16k-common")
        args = parser.parse_args(argv)

        if args.precache:
            return _run_precache(args.asr_model, args.punc_model, args.speaker_model)

        token = os.environ.get("TXHY_GPU_WORKER_TOKEN", "").strip()
        registry = _ModelRegistry()
        server = ThreadingHTTPServer((args.host, args.port), _make_handler(registry, token))
        actual_port = int(server.server_address[1])

        if args.ready_file:
            ready_path = Path(args.ready_file)
            ready_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = ready_path.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(
                    {
                        "port": actual_port,
                        "pid": os.getpid(),
                        "version": WORKER_VERSION,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            tmp_path.replace(ready_path)

        try:
            server.serve_forever()
        finally:
            server.server_close()
        return 0


    if __name__ == "__main__":
        raise SystemExit(_main())
    '''
).replace("__WORKER_VERSION__", WORKER_SCRIPT_VERSION)


def write_worker_script(runtime_dir: Path) -> Path:
    """Atomically write the latest standalone worker_server.py into runtime_dir."""
    runtime_dir.mkdir(parents=True, exist_ok=True)
    script_path = get_gpu_worker_script_path(runtime_dir)
    expected = WORKER_SERVER_SOURCE
    if script_path.is_file():
        try:
            if script_path.read_text(encoding="utf-8") == expected:
                return script_path
        except OSError:
            pass
    tmp_path = script_path.with_suffix(".py.tmp")
    tmp_path.write_text(expected, encoding="utf-8")
    tmp_path.replace(script_path)
    return script_path
