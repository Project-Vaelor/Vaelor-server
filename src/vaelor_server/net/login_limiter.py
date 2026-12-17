import time
from collections import OrderedDict
from dataclasses import dataclass

from vaelor_server import config


@dataclass
class _Entry:
    tokens: float
    bucket_at: float
    touched_at: float
    failures: int = 0
    failed_at: float = 0.0


class LoginRateLimiter:
    def __init__(
        self,
        *,
        ip_capacity: float | None = None,
        ip_refill_rate: float | None = None,
        account_capacity: float | None = None,
        account_refill_rate: float | None = None,
        backoff_after: int | None = None,
        backoff_base: float | None = None,
        backoff_max: float | None = None,
        failure_window: float | None = None,
        idle_ttl: float | None = None,
        max_entries: int | None = None,
    ) -> None:
        def pick(value, default):
            return default if value is None else value

        self.ip_capacity = float(pick(ip_capacity, config.LOGIN_IP_RATE_CAPACITY))
        self.ip_refill_rate = float(pick(ip_refill_rate, config.LOGIN_IP_RATE_REFILL))
        self.account_capacity = float(
            pick(account_capacity, config.LOGIN_ACCOUNT_RATE_CAPACITY)
        )
        self.account_refill_rate = float(
            pick(account_refill_rate, config.LOGIN_ACCOUNT_RATE_REFILL)
        )
        self.backoff_after = int(pick(backoff_after, config.LOGIN_BACKOFF_AFTER))
        self.backoff_base = float(pick(backoff_base, config.LOGIN_BACKOFF_BASE_SECONDS))
        self.backoff_max = float(pick(backoff_max, config.LOGIN_BACKOFF_MAX_SECONDS))
        self.failure_window = float(
            pick(failure_window, config.LOGIN_FAILURE_WINDOW_SECONDS)
        )
        self.max_entries = int(pick(max_entries, config.LOGIN_LIMITER_MAX_ENTRIES))
        self.idle_ttl = float(pick(idle_ttl, config.LOGIN_LIMITER_IDLE_TTL_SECONDS))

        if self.ip_capacity <= 0 or self.account_capacity <= 0:
            raise ValueError("capacity must be > 0")
        if self.ip_refill_rate <= 0 or self.account_refill_rate <= 0:
            raise ValueError("refill_rate must be > 0")
        if self.backoff_after < 0 or self.backoff_base < 0 or self.backoff_max < 0:
            raise ValueError("backoff parameters must be >= 0")
        if self.failure_window <= 0 or self.idle_ttl <= 0 or self.max_entries <= 0:
            raise ValueError("window, ttl and max_entries must be > 0")

        self._ip_entries: OrderedDict[str, _Entry] = OrderedDict()
        self._account_entries: OrderedDict[str, _Entry] = OrderedDict()
        self._last_prune: float | None = None
        self._prune_interval = min(60.0, self.idle_ttl)

    def check(self, ip: str, account: str, now: float | None = None) -> float:
        current = time.monotonic() if now is None else now
        self._prune(current)
        retry_after = self._take(
            self._ip_entries,
            ip,
            self.ip_capacity,
            self.ip_refill_rate,
            current,
        )
        if retry_after > 0:
            return retry_after
        return self._take(
            self._account_entries,
            account,
            self.account_capacity,
            self.account_refill_rate,
            current,
        )

    def backoff_delay(self, ip: str, account: str, now: float | None = None) -> float:
        current = time.monotonic() if now is None else now
        failures = max(
            self._active_failures(
                self._ip_entries.get(ip), current, self.failure_window
            ),
            self._active_failures(
                self._account_entries.get(account), current, self.failure_window
            ),
        )
        if failures < self.backoff_after:
            return 0.0
        exponent = min(failures - self.backoff_after, 30)
        return min(self.backoff_max, self.backoff_base * (2**exponent))

    def record_failure(self, ip: str, account: str, now: float | None = None) -> int:
        current = time.monotonic() if now is None else now
        self._prune(current)
        ip_failures = self._record_failure_entry(
            self._ip_entries, ip, self.ip_capacity, current
        )
        account_failures = self._record_failure_entry(
            self._account_entries,
            account,
            self.account_capacity,
            current,
        )
        return max(ip_failures, account_failures)

    def record_success(self, ip: str, account: str, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        entry = self._account_entries.get(account)
        if entry is None:
            return
        entry.failures = 0
        entry.failed_at = 0.0
        entry.touched_at = current
        self._account_entries.move_to_end(account)

    def _take(
        self,
        entries: OrderedDict[str, _Entry],
        key: str,
        capacity: float,
        refill_rate: float,
        now: float,
    ) -> float:
        entry = entries.get(key)
        if entry is None:
            entry = _Entry(tokens=capacity, bucket_at=now, touched_at=now)
            entries[key] = entry
            while len(entries) > self.max_entries:
                entries.popitem(last=False)
        else:
            entries.move_to_end(key)
            elapsed = max(0.0, now - entry.bucket_at)
            entry.tokens = min(capacity, entry.tokens + elapsed * refill_rate)
            entry.bucket_at = now
            entry.touched_at = now
        if entry.tokens >= 1.0:
            entry.tokens -= 1.0
            return 0.0
        return (1.0 - entry.tokens) / refill_rate

    @staticmethod
    def _active_failures(entry: _Entry | None, now: float, window: float) -> int:
        if entry is None or entry.failures <= 0:
            return 0
        if now - entry.failed_at > window:
            return 0
        return entry.failures

    def _record_failure_entry(
        self,
        entries: OrderedDict[str, _Entry],
        key: str,
        capacity: float,
        now: float,
    ) -> int:
        entry = entries.get(key)
        if entry is None:
            entry = _Entry(tokens=capacity, bucket_at=now, touched_at=now)
            entries[key] = entry
            while len(entries) > self.max_entries:
                entries.popitem(last=False)
        else:
            entry.touched_at = now
            entries.move_to_end(key)
        if entry.failures > 0 and now - entry.failed_at > self.failure_window:
            entry.failures = 0
        entry.failures += 1
        entry.failed_at = now
        return entry.failures

    def _prune(self, now: float) -> None:
        if self._last_prune is None or now - self._last_prune >= self._prune_interval:
            self._last_prune = now
            for entries in (self._ip_entries, self._account_entries):
                stale = [
                    key
                    for key, entry in entries.items()
                    if now - entry.touched_at > self.idle_ttl
                ]
                for key in stale:
                    del entries[key]
        for entries in (self._ip_entries, self._account_entries):
            while len(entries) > self.max_entries:
                entries.popitem(last=False)
