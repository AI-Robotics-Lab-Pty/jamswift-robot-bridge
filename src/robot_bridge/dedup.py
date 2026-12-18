import threading
from collections import deque


class RequestDeduplicator:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._order: deque[str] = deque()
        self._seen: set[str] = set()
        self._lock = threading.Lock()

    def register(self, request_id: str) -> bool:
        with self._lock:
            if request_id in self._seen:
                return False
            self._order.append(request_id)
            self._seen.add(request_id)
            if len(self._order) > self._capacity:
                self._seen.discard(self._order.popleft())
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._order)
