"""Fail-closed NVML and owned Windows Job acceptance sampling. FubukiHanasaki."""

import csv
import ctypes as C
import json
import os
from pathlib import Path
import threading
import time


class NvmlDevice:
    def __init__(self, uuid):
        if os.name != "nt" or not uuid.startswith("GPU-"):
            raise RuntimeError(
                "H3 acceptance requires an explicit Windows NVIDIA GPU UUID"
            )
        self.lib = C.WinDLL(
            str(Path(os.environ["SystemRoot"]) / "System32" / "nvml.dll")
        )
        self.lib.nvmlInit_v2.argtypes = []
        self.lib.nvmlInit_v2.restype = C.c_int
        self.lib.nvmlDeviceGetHandleByUUID.argtypes = [
            C.c_char_p,
            C.POINTER(C.c_void_p),
        ]
        self.lib.nvmlDeviceGetHandleByUUID.restype = C.c_int
        self.handle = C.c_void_p()
        self._check(self.lib.nvmlInit_v2())
        try:
            self._check(
                self.lib.nvmlDeviceGetHandleByUUID(
                    uuid.encode("ascii"), C.byref(self.handle)
                )
            )
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _check(code):
        if code != 0:
            raise RuntimeError("NVML sampling failed: " + str(code))

    def used_bytes(self):
        class Memory(C.Structure):
            _fields_ = [(n, C.c_ulonglong) for n in ("total", "free", "used")]

        data = Memory()
        self.lib.nvmlDeviceGetMemoryInfo.argtypes = [C.c_void_p, C.POINTER(Memory)]
        self.lib.nvmlDeviceGetMemoryInfo.restype = C.c_int
        self._check(self.lib.nvmlDeviceGetMemoryInfo(self.handle, C.byref(data)))
        if not 0 < data.total or not 0 <= data.used <= data.total:
            raise RuntimeError("Invalid NVML device memory sample")
        return data.used

    def close(self):
        self.lib.nvmlShutdown.argtypes = []
        self.lib.nvmlShutdown.restype = C.c_int
        self._check(self.lib.nvmlShutdown())


class VideoMonitor:
    interval = 0.1

    def __init__(self, device, process, directory, profile, admission_available_bytes):
        self.device, self.process, self.directory, self.profile = (
            device,
            process,
            directory,
            profile,
        )
        directory.mkdir(parents=True, exist_ok=False)
        self.csv_path = directory / "samples.csv"
        self.file = self.csv_path.open("w", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        self.writer.writerow(
            [
                "unix_seconds",
                "elapsed_seconds",
                "interval_seconds",
                "gpu_used_bytes",
                "tree_working_set_bytes",
                "job_peak_commit_bytes",
            ]
        )
        self.started_at = time.time()
        self.started = self.previous = time.monotonic()
        self.admission_available_bytes = admission_available_bytes
        self.peaks = {
            "gpu_used_bytes": 0,
            "tree_working_set_bytes": 0,
            "job_peak_commit_bytes": 0,
        }
        self.peak_at = {}
        self.count = 0
        self.max_interval = 0.0
        self.error = None
        self.done = threading.Event()
        self.thread = threading.Thread(
            target=self._run, name="pcc-video-metrics", daemon=True
        )

    def sample(self):
        now, stamp = time.monotonic(), time.time()
        gap = now - self.previous
        rss, commit = self.process.memory_sample()
        used = self.device.used_bytes()
        values = dict(
            gpu_used_bytes=used,
            tree_working_set_bytes=rss,
            job_peak_commit_bytes=commit,
        )
        if any(type(v) is not int or v < 0 for v in values.values()) or rss == 0:
            raise RuntimeError("Invalid owned Job memory sample")
        self.max_interval = max(self.max_interval, gap)
        if gap > 1.0:
            raise RuntimeError("Video resource sampling gap exceeded one second")
        self.writer.writerow([stamp, now - self.started, gap, used, rss, commit])
        self.file.flush()
        self.count += 1
        self.previous = now
        for key, value in values.items():
            if value >= self.peaks[key]:
                self.peaks[key], self.peak_at[key] = value, stamp
        if (
            used > self.profile.peak_vram_mb * 2**20
            or rss > self.profile.peak_working_set_mb * 2**20
        ):
            raise RuntimeError(
                "Video acceptance exceeded the GPU or physical working-set ceiling"
            )

    def _run(self):
        try:
            while not self.done.wait(self.interval):
                self.sample()
        except Exception as exc:
            self.error = str(exc)

    def start(self):
        try:
            self.sample()
            self.thread.start()
        except BaseException as exc:
            self.error = str(exc)
            self.finish()
            raise
        return self

    def check(self):
        if self.error:
            raise RuntimeError(self.error)

    def finish(self, success=False):
        self.done.set()
        if self.thread.ident is not None:
            self.thread.join(timeout=3)
        if self.thread.is_alive():
            raise RuntimeError("Cannot confirm resource sampling stopped")
        if not self.error:
            try:
                self.sample()
            except Exception as exc:
                self.error = str(exc)
        self.file.close()
        summary = dict(
            started_at=self.started_at,
            finished_at=time.time(),
            elapsed_seconds=time.monotonic() - self.started,
            interval_seconds=self.interval,
            max_interval_seconds=self.max_interval,
            sample_count=self.count,
            admission_available_physical_bytes=self.admission_available_bytes,
            peaks=self.peaks,
            peak_at=self.peak_at,
            error=self.error,
            accepted=bool(success and not self.error and self.count >= 2),
            commit_scope="owned Windows Job lifetime peak; fresh process per video task",
            gpu_scope="whole selected GPU including desktop and other processes",
            ram_scope="sum of owned Job process physical working sets at each sample",
        )
        (self.directory / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False), encoding="utf-8"
        )
        if success and not summary["accepted"]:
            raise RuntimeError(self.error or "Insufficient video resource samples")
        return summary
