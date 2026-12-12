"""Real-time events for signed-in browsers, delivered over Server-Sent Events.

Events only say *what changed* (for example, a new message in conversation 12); the browser then
fetches the data through the normal authorized endpoints. Each subscription is tied to one user and
one enterprise, and an event is only delivered to subscribers in the enterprise it belongs to.

The broker lives in this process. Run a single API worker, or replace it with a shared broker
(for example Azure Web PubSub or Redis) before scaling out to several workers.
"""
import asyncio
import json
import threading
from typing import Iterable


class Broker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue, str]]] = {}

    def subscribe(self, user_id: str, enterprise_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subs.setdefault(user_id, []).append((asyncio.get_running_loop(), queue, enterprise_id))
        return queue

    def unsubscribe(self, user_id: str, queue: asyncio.Queue) -> None:
        with self._lock:
            remaining = [s for s in self._subs.get(user_id, []) if s[1] is not queue]
            if remaining:
                self._subs[user_id] = remaining
            else:
                self._subs.pop(user_id, None)

    def online(self, user_ids: Iterable[str], enterprise_id: str) -> set[str]:
        with self._lock:
            return {u for u in user_ids if any(s[2] == enterprise_id for s in self._subs.get(u, ()))}

    def publish(self, user_ids: Iterable[str], enterprise_id: str, event: dict) -> None:
        """Safe to call from request threads; delivery happens on each subscriber's event loop."""
        data = json.dumps(event)
        with self._lock:
            targets = [s for u in set(user_ids) for s in self._subs.get(u, ()) if s[2] == enterprise_id]
        for loop, queue, _ in targets:
            loop.call_soon_threadsafe(_offer, queue, data)


def _offer(queue: asyncio.Queue, data: str) -> None:
    # A stalled browser drops events instead of growing memory; it refetches when it reconnects.
    if not queue.full():
        queue.put_nowait(data)


broker = Broker()
