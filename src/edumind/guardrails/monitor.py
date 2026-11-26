"""In-process guardrail metrics: counts, categories, retries and latency. No text is ever recorded."""

import logging
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager

logger = logging.getLogger("edumind.guardrails")


class GuardrailMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.since = time.time()
            self.checks: Counter = Counter()                       # (guard, action)
            self.categories: Counter = Counter()                   # rejection / warning categories
            self.stages: Counter = Counter()                       # retrieval | generation | output | input | quiz
            self.retries = 0
            self.latency_ms: dict[str, list[float]] = defaultdict(list)

    def record(self, guard: str, action: str, category: str | None = None, stage: str = "", latency_ms: float = 0.0,
               retries: int = 0) -> None:
        with self._lock:
            self.checks[(guard, action)] += 1
            if category and action != "allow":
                self.categories[category] += 1
            if stage and action in ("reject", "retry"):
                self.stages[stage] += 1
            self.retries += retries
            samples = self.latency_ms[guard]
            samples.append(latency_ms)
            if len(samples) > 500:
                del samples[: len(samples) - 500]
        if action != "allow":
            # Metadata only: guard name, outcome, category, stage. Never the message or the model output.
            logger.info("guardrail guard=%s action=%s category=%s stage=%s retries=%d latency_ms=%.2f",
                        guard, action, category, stage, retries, latency_ms)

    @contextmanager
    def timed(self):
        started = time.perf_counter()
        holder = {"ms": 0.0}
        try:
            yield holder
        finally:
            holder["ms"] = (time.perf_counter() - started) * 1000

    def snapshot(self) -> dict:
        with self._lock:
            guards: dict[str, dict] = {}
            for (guard, action), count in self.checks.items():
                entry = guards.setdefault(guard, {"checks": 0, "actions": {}, "latency_ms_avg": 0.0, "latency_ms_max": 0.0})
                entry["checks"] += count
                entry["actions"][action] = count
            for guard, samples in self.latency_ms.items():
                if guard in guards and samples:
                    guards[guard]["latency_ms_avg"] = round(sum(samples) / len(samples), 3)
                    guards[guard]["latency_ms_max"] = round(max(samples), 3)
            return {
                "since": self.since,
                "guards": guards,
                "categories": dict(self.categories),
                "failure_stages": dict(self.stages),
                "retries": self.retries,
            }


monitor = GuardrailMonitor()
