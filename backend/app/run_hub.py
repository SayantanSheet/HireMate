"""Runs agent graphs in background threads and keeps their live events for SSE.

  POST /run       -> hub.launch(thread_id, generator)  (returns immediately)
  GET  /stream    -> async loop reading hub events from index i onwards
Events are also saved in MongoDB (runs.events) so the timeline survives a restart.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterator

from app.logging_setup import get_logger

log = get_logger(__name__)


@dataclass
class Channel:
    events: list[dict] = field(default_factory=list)
    running: bool = False


class RunHub:
    def __init__(self, persist: Callable[[str, dict, str | None], None] | None = None, workers: int = 4) -> None:
        self._channels: dict[str, Channel] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="agent")
        self._persist = persist or (lambda thread_id, event, status: None)

    def channel(self, thread_id: str) -> Channel | None:
        return self._channels.get(thread_id)

    def is_running(self, thread_id: str) -> bool:
        ch = self._channels.get(thread_id)
        return bool(ch and ch.running)

    def launch(self, thread_id: str, make_events: Callable[[], Iterator[dict]]) -> bool:
        """Start a run in the background. Returns False if this thread is already running."""
        with self._lock:
            ch = self._channels.setdefault(thread_id, Channel())
            if ch.running:
                return False
            ch.running = True
            ch.events.append({"type": "started", "at": _now()})
        self._pool.submit(self._work, thread_id, make_events)
        return True

    def _work(self, thread_id: str, make_events: Callable[[], Iterator[dict]]) -> None:
        ch = self._channels[thread_id]
        try:
            for event in make_events():
                event = {**event, "at": _now()}
                status = event["type"] if event["type"] in ("waiting_for_human", "done", "error") else None
                self._persist(thread_id, _small(event), status)
                ch.events.append(event)
        except Exception as e:  # never let a thread die silently
            log.exception("Run crashed")
            ch.events.append({"type": "error", "message": f"Run crashed ({type(e).__name__})", "at": _now()})
            self._persist(thread_id, ch.events[-1], "error")
        finally:
            ch.running = False

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _small(event: dict) -> dict:
    """What we store in runs.events: the timeline only, not the full letter/match."""
    return {k: v for k, v in event.items() if k in ("type", "node", "summary", "message", "at")}
