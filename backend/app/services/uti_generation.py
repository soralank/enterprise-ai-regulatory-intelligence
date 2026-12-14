from collections import deque
import secrets
import string
import threading
import time

MAX_GENERATIONS_PER_HOUR = 5
WINDOW_SECONDS = 60 * 60
UTI_LENGTH = 20
UTI_ALPHABET = string.ascii_uppercase + string.digits

_generation_times: dict[str, deque[float]] = {}
_generated_utis: set[str] = set()
_lock = threading.Lock()


class UTIGenerationRateLimitExceeded(Exception):
    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__("UTI generation limit exceeded.")


def generate_uti(source_ip: str) -> str:
    now = time.monotonic()
    with _lock:
        timestamps = _generation_times.setdefault(source_ip, deque())
        while timestamps and now - timestamps[0] >= WINDOW_SECONDS:
            timestamps.popleft()

        if len(timestamps) >= MAX_GENERATIONS_PER_HOUR:
            retry_after = max(
                1,
                int(WINDOW_SECONDS - (now - timestamps[0]) + 0.999),
            )
            raise UTIGenerationRateLimitExceeded(retry_after)

        uti = _generate_unique_uti()
        timestamps.append(now)
        return uti


def _generate_unique_uti() -> str:
    while True:
        uti = "".join(
            secrets.choice(UTI_ALPHABET) for _ in range(UTI_LENGTH)
        )
        if uti not in _generated_utis:
            _generated_utis.add(uti)
            return uti
