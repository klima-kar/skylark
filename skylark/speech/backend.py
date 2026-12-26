import logging
import math
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from skylark.background import in_thread
from skylark.brand import NAME
from skylark.config import Config
from skylark.i18n import tr
from skylark.speech import container, launch, placement
from skylark.speech.container import IO_DIR
from skylark.speech.launch import Device, Launch
from skylark.speech.placement import GpuUnavailableError
from skylark.speech.worker import Worker, WorkerError

log = logging.getLogger("skylark.backend")

_WATCH_INTERVAL_SECONDS = 2.0
_RETURN_INTERVAL_SECONDS = 30.0
_RETURN_INTERVAL_WHEN_UNUSED_SECONDS = 300.0
_IN_USE_SECONDS = 600
_LOADING_TIMEOUT_SECONDS = 120
_TRIES = 3


@dataclass(frozen=True)
class Status:
    gpu: str
    cpu: str
    active: str | None
    model: str | None
    unload_in: float | None
    note: str


class Backend:
    def __init__(
        self, config: Config, on_change: Callable[[], None], notify: Callable[[str, str], None]
    ) -> None:
        self.config = config
        self._on_change = on_change
        self._notify = notify
        self._workers: dict[Device, Worker] = {}
        self._note: str = tr("model not loaded")
        self._last_used = -math.inf
        self._transcribing = 0
        self._wanted = False
        self._gave_way = False
        self._last_return = -math.inf
        self._lock = threading.RLock()
        self._workers_changed = threading.Condition(self._lock)
        self._stopping = threading.Event()
        IO_DIR.mkdir(parents=True, exist_ok=True)
        in_thread(self._watch, name="backend-monitor")

    def keep_ready(self) -> None:
        with self._lock:
            self._wanted = True
            self._gave_way = False
            self._last_return = -math.inf

    def prepare(self) -> None:
        with self._lock:
            self._last_used = time.monotonic()
            self._wanted = True
            self._load_the_best()
        self._on_change()

    def load_now(self, device: str) -> None:
        with self._lock:
            self._last_used = time.monotonic()
            self._wanted = True
            if device in self._workers:
                return
            if device == Device.CPU:
                self._start_on_cpu()
            elif device == Device.GPU:
                try:
                    self._start_on_gpu()
                except GpuUnavailableError as unavailable:
                    self._notify(f"{NAME}: {tr('GPU not available')}", unavailable.reason)

    def unload(self, device: str, reason: str = "") -> None:
        with self._lock:
            worker = self._workers.pop(Device(device), None)
            if worker is None:
                return
            self._note = reason or self._note
            self._workers_changed.notify_all()
        log.info("unloading %s worker (%s)", device, reason or "not needed")
        in_thread(worker.stop, name=f"stop-{device}")
        self._on_change()

    def unload_all(self, reason: str = "") -> None:
        with self._lock:
            self._wanted = False
            for device in Device:
                self.unload(device, reason or tr("model unloaded"))

    def transcribe(self, audio_file: str, context: str = "", assistant: bool = False) -> dict[str, Any]:
        with self._keeping_workers():
            for _ in range(_TRIES):
                worker = self._wait_for_worker()
                if worker is None:
                    continue
                try:
                    reply = worker.transcribe(audio_file, context, assistant)
                except WorkerError as error:
                    log.warning("%s transcription failed: %s", worker.device, error)
                    self.unload(worker.device, _failure(worker, error))
                else:
                    return {**reply, "backend": worker.device.value, "model": worker.model}
        raise WorkerError(tr("the speech could not be recognized (3 tries)"))

    def status(self) -> Status:
        with self._lock:
            active = self._ready_worker()
            return Status(
                gpu=self._state(Device.GPU),
                cpu=self._state(Device.CPU),
                active=active.device.value if active else None,
                model=active.model if active else None,
                unload_in=self._seconds_to_unload(),
                note=self._note,
            )

    def shutdown(self) -> None:
        with self._lock:
            self._stopping.set()
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.stop()

    def _load_the_best(self, cpu_too: bool = True) -> None:
        if Device.GPU not in self._workers and self.config.mode != "cpu":
            try:
                self._start_on_gpu()
                return
            except GpuUnavailableError as unavailable:
                self._note = unavailable.reason
        if not self._workers and cpu_too:
            self._start_on_cpu()

    def _start_on_gpu(self) -> None:
        model = placement.model_for_gpu(self.config, self._own_gpu_pids())
        self._start(Device.GPU, model, launch.on_gpu(self.config, model))

    def _start_on_cpu(self) -> None:
        self._start(Device.CPU, self.config.cpu_model, launch.on_cpu(self.config))

    def _start(self, device: Device, model: str, how: Launch | None) -> None:
        if self._stopping.is_set():
            return
        if how is None:
            self._note = tr(
                "cannot start on the {where} ({model}): the model or its environment is missing",
                where=device.upper(),
                model=model,
            )
            return
        log.info("starting %s worker (%s): %s", device, model, " ".join(how.command))
        self._workers[device] = Worker(how, self._on_ready, self._on_exit)
        self._on_change()

    def _on_ready(self, worker: Worker) -> None:
        with self._lock:
            if self._workers.get(worker.device) is not worker:
                return
            log.info("%s worker ready in %.1f s", worker.device, worker.load_seconds)
            self._note = tr(
                "{where} ready: {model} (loaded in {seconds:.1f} s)",
                where=worker.device.upper(),
                model=worker.model,
                seconds=worker.load_seconds,
            )
            if worker.device == Device.GPU:
                self._gave_way = False
            self._drop_cpu_once_gpu_serves()
            self._workers_changed.notify_all()
        self._on_change()

    def _on_exit(self, worker: Worker) -> None:
        with self._lock:
            if self._workers.get(worker.device) is not worker:
                return
            del self._workers[worker.device]
            if worker.error:
                self._wanted = False
                log.warning("%s worker died: %s", worker.device, worker.error)
                self._note = _failure(worker, worker.error)
                self._notify(f"{NAME}: {tr('model error')}", f"{worker.device.upper()}: {worker.error}")
            if worker.device == Device.GPU and not worker.ready.is_set() and not self._workers:
                self._start_on_cpu()
            self._workers_changed.notify_all()
        self._on_change()

    @contextmanager
    def _keeping_workers(self) -> Iterator[None]:
        with self._lock:
            self._transcribing += 1
        try:
            yield
        finally:
            with self._lock:
                self._transcribing -= 1
                self._last_used = time.monotonic()
                self._drop_cpu_once_gpu_serves()
            self._on_change()

    def _wait_for_worker(self) -> Worker | None:
        deadline = time.monotonic() + _LOADING_TIMEOUT_SECONDS
        with self._lock:
            if not self._workers:
                self.prepare()
            if not self._workers:
                raise WorkerError(self._note)
            while self._workers:
                if worker := self._ready_worker():
                    return worker
                if not self._workers_changed.wait(deadline - time.monotonic()):
                    raise WorkerError(tr("the model did not load in 2 minutes"))
        return None

    def _ready_worker(self) -> Worker | None:
        workers = (self._workers.get(device) for device in (Device.GPU, Device.CPU))
        return next((worker for worker in workers if worker and worker.ready.is_set()), None)

    def _drop_cpu_once_gpu_serves(self) -> None:
        serving = self._ready_worker()
        if serving and serving.device == Device.GPU and not self._transcribing:
            self.unload(Device.CPU)

    def _own_gpu_pids(self) -> set[int]:
        worker = self._workers.get(Device.GPU)
        return {worker.pid} if worker and worker.pid else set()

    def _state(self, device: Device) -> str:
        worker = self._workers.get(device)
        if worker is None:
            return "off"
        return "ready" if worker.ready.is_set() else "loading"

    def _seconds_to_unload(self) -> float | None:
        if not self._workers or self.config.idle_unload_minutes <= 0:
            return None
        idle = time.monotonic() - self._last_used
        return max(0.0, self.config.idle_unload_minutes * 60 - idle)

    def _watch(self) -> None:
        if shutil.which("docker"):
            _remove_container_of_a_crashed_daemon()
        while not self._stopping.is_set():
            with self._lock:
                if not self._transcribing:
                    self._make_room_on_gpu()
                    self._unload_when_idle()
                    self._stay_ready()
                loaded = bool(self._workers)
            if loaded:
                self._on_change()
            self._stopping.wait(_WATCH_INTERVAL_SECONDS)

    def _make_room_on_gpu(self) -> None:
        worker = self._workers.get(Device.GPU)
        if worker is None:
            return
        loaded = worker.ready.is_set()
        if reason := placement.reason_to_leave_gpu(self.config, self._own_gpu_pids(), loaded):
            self.unload(Device.GPU, reason)
            self._gave_way = True
            self._last_return = time.monotonic()
            if self._in_use():
                self._notify(
                    tr("{name} has left the GPU", name=NAME),
                    tr("{why}. The next dictation runs on the CPU.", why=reason),
                )

    def _stay_ready(self) -> None:
        always_ready = self._wanted and self.config.idle_unload_minutes <= 0
        sleeps_for_others = self.config.mode == "auto" and self._gave_way and not self._in_use()
        pause = _RETURN_INTERVAL_WHEN_UNUSED_SECONDS if sleeps_for_others else _RETURN_INTERVAL_SECONDS
        now = time.monotonic()
        if always_ready and now - self._last_return >= pause:
            self._last_return = now
            self._load_the_best(cpu_too=not sleeps_for_others)

    def _in_use(self) -> bool:
        return time.monotonic() - self._last_used < _IN_USE_SECONDS

    def _unload_when_idle(self) -> None:
        if self._seconds_to_unload() == 0:
            minutes = self.config.idle_unload_minutes
            self.unload_all(tr("unloaded after {minutes:g} idle minutes", minutes=minutes))


def _failure(worker: Worker, error: object) -> str:
    return tr("{where} failed: {error}", where=worker.device.upper(), error=error)


def _remove_container_of_a_crashed_daemon() -> None:
    container.remove(grace_seconds=1)
