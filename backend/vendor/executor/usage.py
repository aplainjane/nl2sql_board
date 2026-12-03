"""Per-task usage with an explicit distinction between zero and unreported counts."""

from dataclasses import asdict, dataclass


def _count(data: dict, *path: str) -> int | None:
    value = data
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value if type(value) is int and value >= 0 else None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0  # Includes cache reads and writes.
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    requests: int = 0
    input_reported_requests: int = 0
    output_reported_requests: int = 0
    cache_read_reported_requests: int = 0
    cache_write_reported_requests: int = 0

    def add(self, usage: dict, raw_usage: dict | None = None) -> "TokenUsage":
        raw = raw_usage or {}
        prompt = _count(raw, "prompt_tokens")
        output = _count(raw, "completion_tokens")
        read = _count(raw, "prompt_tokens_details", "cached_tokens")
        if read is None:
            read = _count(raw, "prompt_cache_hit_tokens")
        if read is None:
            read = _count(raw, "cached_tokens")
        write = _count(raw, "prompt_tokens_details", "cache_write_tokens")
        # Keep Pi's known totals as fallback, but never infer field presence from defaults.
        normalized_input = sum(_count(usage, key) or 0 for key in ("input", "cacheRead", "cacheWrite"))
        return TokenUsage(
            input_tokens=self.input_tokens + (prompt if prompt is not None else normalized_input),
            output_tokens=self.output_tokens + (output if output is not None else _count(usage, "output") or 0),
            cache_read_tokens=self.cache_read_tokens + (read or 0),
            cache_write_tokens=self.cache_write_tokens + (write or 0),
            requests=self.requests + 1,
            input_reported_requests=self.input_reported_requests + (prompt is not None),
            output_reported_requests=self.output_reported_requests + (output is not None),
            cache_read_reported_requests=self.cache_read_reported_requests + (read is not None),
            cache_write_reported_requests=self.cache_write_reported_requests + (write is not None),
        )

    @property
    def cache_hit_rate(self) -> float | None:
        if (self.input_tokens and self.input_reported_requests == self.requests
                and self.cache_read_reported_requests == self.requests):
            return self.cache_read_tokens / self.input_tokens
        return None

    def as_dict(self) -> dict:
        return {**asdict(self), "cache_hit_rate": self.cache_hit_rate}


def format_usage(usage: TokenUsage) -> str:
    def count(value: int, reported: int) -> str:
        if not reported:
            return "N/A"
        return f"{value:,}" + (" (partial)" if reported < usage.requests else "")

    rate = f"{usage.cache_hit_rate:.1%}" if usage.cache_hit_rate is not None else "N/A"
    note = "provider reported" if usage.cache_hit_rate is not None else "cache usage missing or incomplete"
    return (f"tokens: input={count(usage.input_tokens, usage.input_reported_requests)} "
            f"output={count(usage.output_tokens, usage.output_reported_requests)} | "
            f"cache: read={count(usage.cache_read_tokens, usage.cache_read_reported_requests)} "
            f"write={count(usage.cache_write_tokens, usage.cache_write_reported_requests)} | "
            f"cache hit: {rate} ({note})")
