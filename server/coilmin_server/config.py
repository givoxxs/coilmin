"""Settings from the environment, and how many cores a search may use."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

UPLOAD_MB = 10
MAX_ROWS = 5000
MIN_SECONDS = 2
MAX_SECONDS = 600


@dataclass(frozen=True)
class Config:
    data: Path = Path("data")
    web: Path = ROOT / "web" / "dist"
    samples: Path = ROOT / "samples"
    checker: Path = ROOT / "checker"
    password: str | None = field(default=None, repr=False)
    bind: str = "127.0.0.1"  # the address of the computer under which compose.yaml publishes the server
    workers: int = 1  # cores per search
    jobs: int = 1  # searches at the same time
    hosts: frozenset[str] | None = frozenset({"localhost", "127.0.0.1", "[::1]"})  # None: any name is fine
    worker_command: tuple[str, ...] = (sys.executable, "-P", "-m", "coilmin.worker")

    @staticmethod
    def from_env(env: Mapping[str, str] = os.environ) -> Config:
        def folder(name: str, default: Path) -> Path:
            return Path(env[name]) if env.get(name) else default

        return Config(
            data=folder("COILMIN_DATA", Config.data),
            web=folder("COILMIN_WEB", Config.web),
            samples=folder("COILMIN_SAMPLES", Config.samples),
            password=env.get("COILMIN_PASSWORD") or None,
            bind=env.get("COILMIN_BIND") or "127.0.0.1",
            workers=_count(env, "COILMIN_WORKERS", max(1, usable_cores() - 1)),
            jobs=_count(env, "COILMIN_JOBS", 1),
            hosts=_hosts(env.get("COILMIN_HOSTS") or "localhost,127.0.0.1,[::1]"),
        )


def _count(env: Mapping[str, str], name: str, default: int) -> int:
    text = (env.get(name) or "").strip()
    if not text:
        return default
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise ValueError(f"{name} must be a whole number from 1 up, not {text!r}")
    return int(text)


def _hosts(text: str) -> frozenset[str] | None:
    names = {name.strip().lower() for name in text.split(",") if name.strip()}
    return None if "*" in names else frozenset(names)


def usable_cores(cgroup: Path = Path("/sys/fs/cgroup")) -> int:
    """Cores this process may really use: its CPU affinity, and the quota a container was given."""
    cores = float(os.process_cpu_count() or 1)
    with suppress(OSError, ValueError):  # cgroup v2: "200000 100000", or "max 100000" without a limit
        quota, period = (cgroup / "cpu.max").read_text().split()
        cores = min(cores, int(quota) / int(period))
    with suppress(OSError, ValueError):  # cgroup v1: -1 without a limit
        quota_us = int((cgroup / "cpu/cpu.cfs_quota_us").read_text())
        if quota_us > 0:
            cores = min(cores, quota_us / int((cgroup / "cpu/cpu.cfs_period_us").read_text()))
    return max(1, int(cores))
