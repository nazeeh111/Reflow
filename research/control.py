"""Reflow scheduling experiments.

This evaluator consumes device measurements. The release does not dynamically
evict graphs. Keep plans separate from effects and re-observe after each effect.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import isfinite

POLICIES = {"eager", "fixed", "chunked", "batch", "reuse", "joint"}


def _counts(*values):
    if any(type(v) is not int or v < 0 for v in values):
        raise ValueError("expected nonnegative integer measurements")


def _owners(values):
    if not isinstance(values, (set, frozenset)) or not all(isinstance(x,str) and x for x in values):
        raise ValueError("invalid allocation owner set")
    return frozenset(values)


@dataclass(frozen=True)
class Signature:
    # Replays require *all* of these to agree, including the allocation epoch.
    weights: str
    tokenizer: str
    backend: str
    device: str
    dtype: str
    kv_layout: str
    shapes: tuple[int, ...]
    addresses: tuple[int, ...]
    allocation_epoch: int

    def __post_init__(self):
        _counts(self.allocation_epoch)
        for key in ("shapes","addresses"):
            values = tuple(getattr(self,key))
            if not values or any(type(v) is not int or v <= 0 for v in values):
                raise ValueError("unobserved graph dimensions or addresses")
            object.__setattr__(self, key, values)


@dataclass(frozen=True)
class Allocation:
    # One physical allocation, not one logical graph, cache key or view.
    handle: str
    owners: frozenset[str]
    reserved: int
    exclusive: bool = False
    releasable: bool = False
    in_flight: int = 0
    completion_observed: bool = False

    def __post_init__(self):
        _counts(self.reserved, self.in_flight)
        if not isinstance(self.handle, str) or not self.handle or any(type(flag) is not bool for flag in
                (self.exclusive, self.releasable, self.completion_observed)):
            raise ValueError("unknown physical allocation or release state")
        object.__setattr__(self, "owners", _owners(self.owners))

    def reclaimable(self, discarded, live):
        return bool(self.owners) and self.owners.issubset(discarded) and self.owners.isdisjoint(live) \
            and self.exclusive and self.releasable and not self.in_flight and self.completion_observed


@dataclass(frozen=True)
class Device:
    signature: Signature
    free: int
    reserve: int
    allocations: tuple[Allocation, ...] = ()
    live: frozenset[str] = frozenset()
    observation: int = 0

    def __post_init__(self):
        _counts(self.free, self.reserve, self.observation)
        # Snapshot every collection so a later allocator mutation cannot
        # change both the decision and its reference state in place.
        object.__setattr__(self, "allocations", tuple(self.allocations))
        object.__setattr__(self, "live", _owners(self.live))
        ids = {a.handle for a in self.allocations}
        if len(ids) != len(self.allocations):
            raise ValueError("duplicate physical handle")

    def retirement(self, discarded):
        """Only identify candidates. No credit until a new physical reading."""
        return tuple(a.handle for a in self.allocations if a.reclaimable(discarded, self.live))


@dataclass(frozen=True)
class Request:
    request: str
    remaining_ms: float  # absolute deadline less now, including all queue time
    prefix: str | None = None
    age_ms: float = 0


@dataclass(frozen=True)
class Profile:
    name: str
    mode: str  # eager, replay or capture
    signature: Signature
    batch: int
    prefill: int
    service_ms: float
    scratch_peak: int
    kv_growth: int
    capture_ms: float = 0
    capture_peak: int = 0
    graph_retained: int = 0
    graph: str | None = None
    prefix: str | None = None
    verified: bool = False
    host_p99_ms: float = 0
    warm_hits: int = 0
    eager_ms: float = 0

    def __post_init__(self):
        _counts(self.batch, self.prefill, self.scratch_peak, self.kv_growth,
                self.capture_peak, self.graph_retained, self.warm_hits)
        if type(self.verified) is not bool:
            raise ValueError("unknown verification state")
        if self.mode not in ("eager", "capture", "replay") or min(self.batch, self.prefill) < 1:
            raise ValueError("invalid profile")
        values = (self.scratch_peak, self.kv_growth, self.capture_peak, self.graph_retained,
                  self.host_p99_ms, self.capture_ms, self.service_ms, self.eager_ms, self.warm_hits)
        if any(not isfinite(v) or v < 0 for v in values) or self.service_ms <= 0:
            raise ValueError("unmeasured or invalid cost")
        if self.mode == "capture" and (not self.graph or not self.capture_ms or not self.capture_peak
                                       or self.capture_peak < self.graph_retained):
            raise ValueError("capture needs full peak, residency and duration")
        if self.mode == "replay" and not self.graph:
            raise ValueError("replay needs a resident graph identity")
        if self.mode == "eager" and self.graph is not None:
            raise ValueError("eager execution cannot replay a graph")

    def extra_bytes(self):
        # A replay's resident graph and current KV are already charged to the
        # free-byte reading. New KV is live through both capture and execution.
        if self.mode == "capture":
            return self.kv_growth + max(self.capture_peak, self.graph_retained + self.scratch_peak)
        return self.kv_growth + self.scratch_peak


@dataclass(frozen=True)
class Decision:
    profile: Profile
    requests: tuple[str, ...]
    observation: int
    predicted_on_time: int
    elapsed_ms: float
    snapshot: Device


def choose(state, requests, profiles, policy, responsiveness_ms, *, default_chunk=256, small_chunk=64):
    """Compare calibrated profiles. Never block on a speculative release."""
    if policy not in POLICIES or responsiveness_ms <= 0 or not isfinite(responsiveness_ms):
        raise ValueError("invalid policy or responsiveness limit")
    if len(set(q.request for q in requests)) != len(requests):
        raise ValueError("duplicate request id")
    if any(not isfinite(q.remaining_ms) or not isfinite(q.age_ms) or q.age_ms < 0 for q in requests):
        raise ValueError("invalid request timing")
    ready = sorted([q for q in requests if q.remaining_ms > 0],
                   key=lambda r: (r.remaining_ms, -r.age_ms, r.request))
    # Every backing allocation must be safe. One observed page alone
    # cannot establish that an entire shared prefix or graph is resident.
    owners = set().union(*(a.owners for a in state.allocations))
    blocked = set().union(*(a.owners for a in state.allocations
                            if not a.reserved or a.in_flight or not a.completion_observed))
    resident = owners - blocked
    # Read-only prefix pages may be shared. A graph can write to static
    # buffers, including a physical allocation shared with a different key.
    pinned = set().union(*(a.owners for a in state.allocations if not a.owners.isdisjoint(state.live)))
    eligible = []
    for p in profiles:
        if not p.verified or p.signature != state.signature or p.host_p99_ms > responsiveness_ms:
            continue
        if p.batch > len(ready) or p.extra_bytes() + state.reserve > state.free:
            continue
        if policy in {"eager", "chunked", "batch", "reuse"} and p.mode != "eager":
            continue
        if policy == "fixed" and p.mode == "capture":
            continue
        if policy in {"eager", "fixed", "chunked"} and p.batch != 1:
            continue
        if policy != "joint" and p.prefill != (small_chunk if policy == "chunked" else default_chunk):
            continue
        if p.mode == "replay" and (p.graph not in resident or p.graph in pinned):
            continue
        if p.mode == "capture":
            if state.live or p.graph in owners or (p.eager_ms - p.service_ms) * p.warm_hits <= p.capture_ms:
                continue
        if p.prefix is not None and (policy not in {"joint", "reuse"} or p.prefix not in resident):
            continue
        # A request with too little remaining time must not make later,
        # feasible arrivals invisible. Never silently shrink a captured batch.
        elapsed = p.service_ms + (p.capture_ms if p.mode == "capture" else 0)
        # Optional graph construction must never consume an urgent request's
        # remaining budget merely to improve a later request.
        if p.mode == "capture" and any(r.remaining_ms < elapsed for r in ready):
            continue
        compatible = [r for r in ready if p.prefix is None or r.prefix == p.prefix]
        if len(compatible) < p.batch:
            continue
        timely = [r for r in compatible if r.remaining_ms >= elapsed]
        count = min(len(timely), p.batch)
        if not count:
            continue
        jobs = (timely + [r for r in compatible if r.remaining_ms < elapsed])[:p.batch]
        jobs.sort(key=lambda r: (r.remaining_ms, -r.age_ms, r.request))
        decision = Decision(p, tuple(r.request for r in jobs), state.observation, count, elapsed, state)
        eligible.append(decision)
    # Prefer no new capture on ties. The caller keeps unscheduled requests in
    # the ledger, and counts all expired and rejected work.
    return max(eligible, key=lambda d: (d.predicted_on_time / d.elapsed_ms,
                                      d.predicted_on_time, d.profile.mode != "capture",
                                      -d.profile.extra_bytes()), default=None)


def recheck(plan, current):
    """A changed owner/epoch/byte observation invalidates a proposal."""
    return bool(plan and plan.profile.verified and plan.snapshot == current and
                plan.observation == current.observation and
                plan.profile.signature == current.signature and
                plan.profile.extra_bytes() + current.reserve <= current.free and
                (plan.profile.mode != "capture" or not current.live))


def measured_release(before, after):
    if (after.observation <= before.observation or before.signature.device != after.signature.device
            or before.signature.backend != after.signature.backend):
        raise ValueError("unmatched device readings")
    # This is a change in headroom. It is not attributed to a specific owner.
    return max(0, after.free - before.free)


def fallback(profiles, unsafe_signature):
    """Quarantine a mismatching optimized path. No retry from a dirty KV tail."""
    return tuple(replace(p, verified=False) if p.signature == unsafe_signature and
                 (p.mode != "eager" or p.prefix is not None or p.batch > 1) else p for p in profiles)
