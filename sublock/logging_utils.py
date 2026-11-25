"""Lightweight UTC-stamped stdout+file tee logger for sublock runs."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
import sys


def utc_stamp() -> str:
    """Sortable UTC timestamp for filenames, e.g. 20261125_054500."""
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


class _TeeStream:
    def __init__(self, stream, log_file):
        self._stream = stream
        self._log_file = log_file

    def write(self, data: str) -> int:
        self._stream.write(data)
        self._log_file.write(data)
        self._log_file.flush()
        return len(data)

    def flush(self) -> None:
        self._stream.flush()
        self._log_file.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def setup_run_logging(run_tag: str, log_dir: str = "logs") -> tuple[str, Path]:
    """Tees stdout & stderr into `logs/<run_tag>_<UTC_STAMP>.log` and returns (stamp, log_path)."""
    stamp = utc_stamp()
    p = Path(log_dir)
    p.mkdir(parents=True, exist_ok=True)
    log_path = p / f"{run_tag}_{stamp}.log"
    fh = log_path.open("a", encoding="utf-8")
    sys.stdout = _TeeStream(sys.stdout, fh)
    sys.stderr = _TeeStream(sys.stderr, fh)
    print(f"[sublock] UTC timestamp: {stamp} | Log file: {log_path}")
    return stamp, log_path