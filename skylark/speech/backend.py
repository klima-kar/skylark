"""Where Whisper runs: nothing loaded by default; the first press loads it on the GPU when the GPU
is free (else on the CPU); it stays loaded until ``idle_unload_minutes`` without dictation.

- Loading starts on the button press, so it overlaps with speaking.
- On the CPU because the GPU was busy: each press checks the GPU again and moves there when
  free; the CPU model serves until the GPU one is ready, then it is unloaded.
- On the GPU: when another compute process opens /dev/kfd, another program takes ``gpu_lock``, or
  VRAM runs out (a game), the GPU model is unloaded and the next dictation goes to the CPU.
"""

from __future__ import annotations

import json
import logging
import queue
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from skylark.speech import gpu
from skylark.brand import NAME
from skylark.config import Config
from skylark.paths import RUNTIME_DIR, STATE_DIR
from skylark.speech.models import MODELS
from skylark.i18n import tr

log = logging.getLogger("skylark.backend")

IO_DIR = RUNTIME_DIR / "io"
GPU_CONTAINER = "skylark-gpu"
MONITOR_SECS = 2.0
# Below this much free VRAM while loaded, the GPU model makes room (a game is loading).
VRAM_PANIC_GB = 0.4


class WorkerError(RuntimeError):
    pass


class WorkerProc:
    """One worker process (GPU container or CPU venv) and its JSON-lines protocol."""

    def __init__(self, kind: str, model: str, argv: list[str], on_event: Callable[["WorkerProc", str], None],
                 env: dict[str, str] | None = None):
        self.kind = kind
        self.model = model
        self.argv = argv
        self.container = argv[0] == "podman"
        self.on_event = on_event
        self.ready = threading.Event()
        self.dead = threading.Event()
        self.error: str | None = None
        self.load_s: float | None = None
        self.started = time.monotonic()
        self.pid: int | None = None
        self._replies: dict[int, queue.Queue] = {}
        self._next_id = 0
        self._lock = threading.Lock()
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self._stderr = open(STATE_DIR / f"worker-{kind}.log", "w")
        self.proc = subprocess.Popen(
            argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._stderr, text=True, bufsize=1,
            env=env,
        )
        threading.Thread(target=self._read, daemon=True, name=f"worker-{kind}").start()

    def _read(self) -> None:
        assert self.proc.stdout
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("event") == "ready":
                self.load_s = msg.get("load_s")
                self.pid = self._find_pid()
                self.ready.set()
                self.on_event(self, "ready")
            elif msg.get("event") == "error":
                self.error = msg.get("error")
            elif "id" in msg:
                q = self._replies.pop(msg["id"], None)
                if q:
                    q.put(msg)
        self.proc.wait()
        if not self.ready.is_set() and not self.error:
            tail = (STATE_DIR / f"worker-{self.kind}.log").read_text(errors="replace").strip().splitlines()
            self.error = tail[-1] if tail else tr("the speech engine ended with code {code}", code=self.proc.returncode)
        self.dead.set()
        for q in self._replies.values():
            q.put({"error": self.error or tr("the speech engine has stopped")})
        self.on_event(self, "exit")

    def _find_pid(self) -> int | None:
        if not self.container:
            return self.proc.pid
        try:
            out = subprocess.run(["podman", "inspect", "-f", "{{.State.Pid}}", GPU_CONTAINER],
                                 capture_output=True, text=True, timeout=10).stdout.strip()
            return int(out) if out.isdigit() else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def wait_ready(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.ready.wait(0.1):
                return True
            if self.dead.is_set():
                return False
        return False

    def transcribe(self, audio_file: str, context: str = "", assistant: bool = False, timeout: float = 120) -> dict:
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            q: queue.Queue = queue.Queue()
            self._replies[rid] = q
            try:
                assert self.proc.stdin
                req = {"id": rid, "audio": audio_file, "context": context, "assistant": assistant}
                self.proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                self.proc.stdin.flush()
            except (BrokenPipeError, OSError) as ex:
                self._replies.pop(rid, None)
                raise WorkerError(tr("the speech engine ({where}) does not answer: {error}", where=self.kind.upper(), error=ex)) from ex
        try:
            reply = q.get(timeout=timeout)
        except queue.Empty as ex:
            raise WorkerError(tr("the speech engine ({where}) gave no answer in {seconds:.0f} s", where=self.kind.upper(), seconds=timeout)) from ex
        if reply.get("error"):
            raise WorkerError(reply["error"])
        return reply

    def stop(self) -> None:
        if self.proc.poll() is None:
            try:
                assert self.proc.stdin
                self.proc.stdin.write('{"cmd": "quit"}\n')
                self.proc.stdin.flush()
                self.proc.wait(timeout=5)
            except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        if self.container:
            subprocess.run(["podman", "rm", "-f", "-t", "2", GPU_CONTAINER],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._stderr.close()


@dataclass
class Status:
    gpu: str  # "off" | "loading" | "ready"
    cpu: str
    active: str | None  # the one that transcribes now: "gpu" | "cpu" | None
    model: str | None
    unload_in: float | None  # seconds until idle unload
    note: str  # why the GPU is not used, or the last event


class Backend:
    def __init__(self, cfg: Config, on_change: Callable[[], None], notify: Callable[[str, str], None]):
        self.cfg = cfg
        self.on_change = on_change
        self.notify = notify
        self.gpu: WorkerProc | None = None
        self.cpu: WorkerProc | None = None
        self.last_used = 0.0
        self.note = tr("model not loaded")
        self.busy = 0
        self._lock = threading.RLock()
        self._stopping = False
        IO_DIR.mkdir(parents=True, exist_ok=True)
        # WHY: a crashed daemon leaves the container behind, holding VRAM.
        if shutil.which("podman"):
            threading.Thread(target=subprocess.run, args=(["podman", "rm", "-f", "-t", "1", GPU_CONTAINER],),
                             kwargs={"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}, daemon=True).start()
        threading.Thread(target=self._monitor, daemon=True, name="backend-monitor").start()

    # ---- workers -------------------------------------------------------------------------

    def _gpu_argv(self, name: str) -> list[str] | None:
        model = self.cfg.model_path(name)
        if model is None:
            return None
        if gpu.runtime(self.cfg.gpu_runtime) == "venv":
            return [str(Path(self.cfg.cpu_python).expanduser()), "-I", str(WORKER), "--model", str(model),
                    "--device", "cuda", "--compute", "float16", *self._decode_args()]
        models = self.cfg.models_path
        inside = "/data/models/" + str(model.relative_to(models)) if model.is_relative_to(models) else "/data/model"
        extra = [] if model.is_relative_to(models) else ["-v", f"{model}:/data/model:ro"]
        return [
            "podman", "run", "--rm", "-i", "--name", GPU_CONTAINER,
            "--device", "/dev/kfd", "--device", "/dev/dri",
            "--security-opt", "seccomp=unconfined", "--security-opt", "label=disable", "--ipc", "host",
            # WHY: without it a GPU job once forced a full GPU reset.
            "-e", "CT2_CUDA_ALLOCATOR=cub_caching", "-e", "PYTHONWARNINGS=ignore", "-e", "HF_HUB_OFFLINE=1",
            "-v", f"{models}:/data/models:ro", *extra,
            "-v", f"{IO_DIR}:{IO_DIR}",
            "-v", f"{WORKER}:/app/worker.py:ro",
            "--entrypoint", "python3", self.cfg.image, "/app/worker.py",
            "--model", inside, "--device", "cuda", "--compute", "float16", *self._decode_args(),
        ]

    def _cpu_argv(self, _name: str = "") -> list[str] | None:
        model = self.cfg.model_path(self.cfg.cpu_model)
        python = Path(self.cfg.cpu_python).expanduser()
        if model is None or not python.exists():
            return None
        return [str(python), "-I", str(WORKER), "--model", str(model), "--device", "cpu",
                "--compute", "int8", "--threads", str(self.cfg.cpu_threads), *self._decode_args()]

    def _decode_args(self) -> list[str]:
        args = ["--language", self.cfg.spoken, "--beam-size", str(self.cfg.beam_size), "--prompt", self.cfg.style,
                "--assistant-prompt", self.cfg.command_style]
        if self.cfg.hotwords:
            args += ["--hotwords", *self.cfg.hotwords]
        if self.cfg.vocabulary:
            args += ["--vocabulary", *self.cfg.vocabulary]
        if names := self.cfg.command_words:
            args += ["--assistant-vocabulary", *names]
        return args

    def _own_pids(self) -> set[int]:
        return {w.pid for w in (self.gpu,) if w and w.pid}

    def gpu_models(self) -> list[str]:
        names = [self.cfg.gpu_model, self.cfg.gpu_fallback_model]
        return [n for i, n in enumerate(names) if n and n not in names[:i]]

    def gpu_missing(self) -> str | None:
        """What this computer lacks to run Whisper on the GPU at all; None = nothing."""
        how = gpu.runtime(self.cfg.gpu_runtime)
        if how is None:
            return tr("no supported graphics card (AMD with ROCm, or NVIDIA)")
        if how == "podman" and not gpu.image_exists(self.cfg.image):
            return tr("the image {image} is missing (./install.sh --gpu)", image=self.cfg.image)
        if how == "venv" and gpu.cuda_env(Path(self.cfg.cpu_python).expanduser()) is None:
            return tr("Whisper's environment lacks the CUDA libraries (./install.sh --gpu)")
        return None

    def gpu_verdict(self) -> tuple[gpu.Verdict, str | None]:
        """May the GPU take a model now, and which one: the best that fits in free VRAM."""
        if self.cfg.mode == "cpu":
            return gpu.Verdict(False, tr("mode: CPU only")), None
        if missing := self.gpu_missing():
            return gpu.Verdict(False, missing), None
        first: gpu.Verdict | None = None
        for name in self.gpu_models():
            if self.cfg.model_path(name) is None:
                verdict = gpu.Verdict(False, tr("the model {name} is not in {folder}", name=name, folder=self.cfg.models_dir))
            elif self.cfg.mode == "gpu":
                return gpu.Verdict(True, tr("mode: GPU only")), name
            else:
                need = (MODELS[name].vram_gb if name in MODELS else 5.4)
                verdict = gpu.check(need, self.cfg.gpu_reserve_gb,
                                    Path(self.cfg.gpu_lock).expanduser(), self._own_pids())
                if verdict.ok:
                    return verdict, name
            first = first or verdict
        return first or gpu.Verdict(False, tr("no model for the GPU")), None

    def _start(self, kind: str, model: str | None = None) -> WorkerProc | None:
        model = model or (self.cfg.gpu_model if kind == "gpu" else self.cfg.cpu_model)
        argv = self._gpu_argv(model) if kind == "gpu" else self._cpu_argv(model)
        if argv is None:
            self.note = tr("cannot start on the {where} ({model}): the model or its environment is missing", where=kind.upper(), model=model)
            return None
        log.info("starting %s worker (%s): %s", kind, model, " ".join(argv))
        env = gpu.cuda_env(Path(self.cfg.cpu_python).expanduser()) if kind == "gpu" and argv[0] != "podman" else None
        w = WorkerProc(kind, model, argv, self._on_worker_event, env)
        if kind == "gpu":
            self.gpu = w
        else:
            self.cpu = w
        self.on_change()
        return w

    def _on_worker_event(self, w: WorkerProc, event: str) -> None:
        with self._lock:
            if event == "ready":
                log.info("%s worker ready in %.1f s", w.kind, w.load_s or 0)
                self.note = tr("{where} ready: {model} (loaded in {seconds:.1f} s)", where=w.kind.upper(), model=w.model, seconds=w.load_s)
                if w.kind == "gpu" and self.cpu and self.busy == 0:
                    self._unload("cpu")
            elif event == "exit":
                if w is self.gpu:
                    self.gpu = None
                elif w is self.cpu:
                    self.cpu = None
                else:
                    return
                if not self._stopping and w.error:
                    log.warning("%s worker died: %s", w.kind, w.error)
                    self.note = tr("{where} failed: {error}", where=w.kind.upper(), error=w.error)
                    self.notify(f"{NAME}: {tr('model error')}", f"{w.kind.upper()}: {w.error}")
        self.on_change()

    def _unload(self, kind: str, why: str | None = None) -> None:
        w = self.gpu if kind == "gpu" else self.cpu
        if w is None:
            return
        if kind == "gpu":
            self.gpu = None
        else:
            self.cpu = None
        if why:
            self.note = why
        log.info("unloading %s worker%s", kind, f" ({why})" if why else "")
        threading.Thread(target=w.stop, daemon=True, name=f"stop-{kind}").start()
        self.on_change()

    # ---- what the daemon calls -----------------------------------------------------------

    def prepare(self) -> None:
        """On press: start loading where the next transcription should run."""
        with self._lock:
            self.last_used = time.monotonic()
            if self.gpu is None and self.cfg.mode != "cpu":
                verdict, model = self.gpu_verdict()
                if verdict.ok:
                    self._start("gpu", model)
                    return
                self.note = verdict.reason
            if self.gpu is None and self.cpu is None:
                self._start("cpu")
        self.on_change()

    def load_now(self, kind: str) -> None:
        with self._lock:
            self.last_used = time.monotonic()
            if kind == "gpu" and self.gpu is None:
                verdict, model = self.gpu_verdict()
                if not verdict.ok:
                    self.notify(f"{NAME}: {tr('GPU not available')}", verdict.reason)
                    return
                self._start("gpu", model)
            elif kind == "cpu" and self.cpu is None:
                self._start("cpu")

    def unload_all(self, why: str = "") -> None:
        why = why or tr("model unloaded")
        with self._lock:
            self._unload("gpu", why)
            self._unload("cpu", why)

    def transcribe(self, audio_file: str, context: str = "", assistant: bool = False) -> dict:
        with self._lock:
            self.busy += 1
        try:
            for _attempt in range(3):
                w = self._pick()
                try:
                    reply = w.transcribe(audio_file, context, assistant)
                    reply["backend"] = w.kind
                    reply["model"] = w.model
                    return reply
                except WorkerError as ex:
                    log.warning("%s transcription failed: %s", w.kind, ex)
                    with self._lock:
                        self._unload(w.kind, tr("{where} failed: {error}", where=w.kind.upper(), error=ex))
            raise WorkerError(tr("the speech could not be recognized (3 tries)"))
        finally:
            with self._lock:
                self.busy -= 1
                self.last_used = time.monotonic()
                if self.gpu and self.gpu.ready.is_set() and self.cpu and self.busy == 0:
                    self._unload("cpu")
            self.on_change()

    def _pick(self) -> WorkerProc:
        """The worker for this clip: a ready GPU, else a ready CPU while the GPU loads, else wait."""
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            with self._lock:
                g, c = self.gpu, self.cpu
                if g and g.ready.is_set():
                    return g
                if c and c.ready.is_set():
                    return c
                if g is None and c is None:
                    self.prepare()
                    continue
                if g and g.dead.is_set() and c is None:
                    self._start("cpu")
                    continue
            # WHY: the GPU is still loading: wait for whichever comes up first.
            for w in (g, c):
                if w and w.wait_ready(0.05):
                    return w
        raise WorkerError(tr("the model did not load in 2 minutes"))

    # ---- background ----------------------------------------------------------------------

    def _monitor(self) -> None:
        while True:
            time.sleep(MONITOR_SECS)
            changed = False
            with self._lock:
                if self._stopping:
                    return
                if self.gpu and self.cfg.mode != "gpu":
                    foreign = gpu.kfd_pids() - self._own_pids()
                    v = gpu.vram_gb()
                    why = None
                    if self.gpu.ready.is_set() and foreign:
                        names = ", ".join(gpu.process_name(p) for p in sorted(foreign))
                        why = tr("left the GPU to: {names}", names=names)
                    elif gpu.lock_held(Path(self.cfg.gpu_lock).expanduser()):
                        why = tr("left the GPU to another job (gpu_lock)")
                    elif v and v[1] - v[0] < VRAM_PANIC_GB:
                        why = tr("left the GPU: little VRAM ({free:.1f} GB free)", free=v[1] - v[0])
                    if why and self.busy == 0:
                        self._unload("gpu", why)
                        self.notify(tr("{name} has left the GPU", name=NAME), tr("{why}. The next dictation runs on the CPU.", why=why))
                        changed = True
                idle = time.monotonic() - self.last_used
                if (self.gpu or self.cpu) and self.busy == 0 and 0 < self.cfg.idle_unload_minutes * 60 < idle:
                    self.unload_all(tr("unloaded after {minutes:g} idle minutes", minutes=self.cfg.idle_unload_minutes))
                    changed = True
            if changed or self.gpu or self.cpu:
                self.on_change()

    def status(self) -> Status:
        def st(w: WorkerProc | None) -> str:
            return "off" if w is None else ("ready" if w.ready.is_set() else "loading")

        with self._lock:
            g, c = st(self.gpu), st(self.cpu)
            active = "gpu" if g == "ready" else ("cpu" if c == "ready" else None)
            model = {"gpu": self.gpu, "cpu": self.cpu}.get(active or "")
            model = model.model if model else None
            unload_in = None
            if (self.gpu or self.cpu) and self.cfg.idle_unload_minutes > 0:
                unload_in = max(0.0, self.cfg.idle_unload_minutes * 60 - (time.monotonic() - self.last_used))
            return Status(g, c, active, model, unload_in, self.note)

    def shutdown(self) -> None:
        with self._lock:
            self._stopping = True
            workers = [w for w in (self.gpu, self.cpu) if w]
            self.gpu = self.cpu = None
        for w in workers:
            w.stop()
