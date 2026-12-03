"""Report work within the current analysis stage without flooding the desktop IPC."""
from time import monotonic


class ScanProgress:
    def __init__(self, send):
        self.send = send

    def stage(self, label):
        self.label = label
        self.last_value = None
        self.last_sent = None
        self.send({"label": label, "percent": None})

    def update(self, done, total):
        if total == 0:
            return
        percent = None if total is None else min(100, done * 100 // total)
        value = done if percent is None else percent
        if value == self.last_value:
            return
        now = monotonic()
        if self.last_sent is not None and now - self.last_sent < 0.15 and percent != 100:
            return
        self.last_value, self.last_sent = value, now
        event = {"label": self.label, "percent": percent}
        if total is None:
            event["files"] = done
        self.send(event)


def tracked(items, progress):
    """Count an item only after the caller has finished processing it."""
    if progress is None:
        yield from items
        return
    total = len(items)
    progress(0, total)
    for done, item in enumerate(items, 1):
        yield item
        progress(done, total)


IO_WORK_UNIT = 256 * 1024
INITIAL_THROUGHPUT_BPS = 45 * 1024 * 1024


def item_work(size: int, *, hash_reads: int = 1, io_ops: int = 1) -> int:
    """Combine byte-read work and per-file I/O overhead into a single progress unit."""
    return max(0, int(size)) * max(0, int(hash_reads)) + max(0, int(io_ops)) * IO_WORK_UNIT


class TaskProgress:
    """Throttled progress and smoothed ETA reporter for move, undo, and rollback stages."""

    def __init__(self, send, *, phase: str = "check", cancelable: bool = True):
        self.send = send
        self.phase = phase
        self.cancelable = cancelable
        self.label = ""
        self.stage_started = monotonic()
        self.last_sent: float | None = None
        self.last_key = None
        self.ema_rate: float | None = None
        self.last_eta: int | None = None

    def start(
        self,
        label: str,
        total_work: int,
        total_files: int,
        *,
        phase: str | None = None,
        cancelable: bool | None = None,
    ):
        self.label = label
        if phase is not None:
            self.phase = phase
        if cancelable is not None:
            self.cancelable = cancelable
        now = monotonic()
        self.stage_started = now
        self.last_sent = now
        self.ema_rate = None
        total_work = max(0, int(total_work))
        total_files = max(0, int(total_files))
        initial_eta = (
            max(1, round(total_work / INITIAL_THROUGHPUT_BPS))
            if total_files > 0 and total_work > 0
            else None
        )
        self.last_eta = initial_eta
        percent = 0 if total_work > 0 else None
        self.last_key = (self.label, percent, 0, initial_eta)
        self.send(
            {
                "label": self.label,
                "percent": percent,
                "done": 0,
                "total": total_work,
                "filesDone": 0,
                "filesTotal": total_files,
                "phase": self.phase,
                "cancelable": self.cancelable,
                "etaSeconds": initial_eta,
            }
        )

    def update(
        self,
        done_work: int,
        total_work: int,
        files_done: int,
        files_total: int,
        *,
        force: bool = False,
    ):
        total_work = max(0, int(total_work))
        done_work = max(0, min(int(done_work), total_work)) if total_work > 0 else max(0, int(done_work))
        files_total = max(0, int(files_total))
        files_done = max(0, min(int(files_done), files_total)) if files_total > 0 else max(0, int(files_done))
        percent = None if total_work <= 0 else min(100, int(done_work * 100 // total_work))
        finished = (total_work > 0 and done_work >= total_work) or (
            files_total > 0 and files_done >= files_total
        )
        now = monotonic()
        if not force and not finished and self.last_sent is not None and now - self.last_sent < 0.15:
            return
        if finished:
            eta = 0
        elif total_work > 0:
            elapsed = now - self.stage_started
            if elapsed >= 0.25 and done_work > 0:
                measured_rate = done_work / elapsed
                self.ema_rate = (
                    measured_rate
                    if self.ema_rate is None
                    else (0.35 * measured_rate + 0.65 * self.ema_rate)
                )
                remaining = max(0, total_work - done_work)
                eta = (
                    max(1, round(remaining / self.ema_rate))
                    if self.ema_rate > 0
                    else self.last_eta
                )
            else:
                eta = self.last_eta
        else:
            eta = None
        key = (self.label, percent, files_done, eta)
        if not force and not finished and key == self.last_key:
            return
        self.last_key = key
        self.last_sent = now
        self.last_eta = eta
        self.send(
            {
                "label": self.label,
                "percent": percent,
                "done": done_work,
                "total": total_work,
                "filesDone": files_done,
                "filesTotal": files_total,
                "phase": self.phase,
                "cancelable": self.cancelable,
                "etaSeconds": eta,
            }
        )
