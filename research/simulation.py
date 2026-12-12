"""A deterministic queue and memory experiment. This module performs no inference.

All times are integer microseconds. The GPU-like parameters are sensitivity
assumptions. Never publish a simulation record as a measured serving trial.
"""
from __future__ import annotations

from collections import Counter, OrderedDict, deque
from dataclasses import dataclass, field, replace
from math import ceil

from .control import Allocation, Device, Profile, Signature, measured_release, fallback

MIB = 1 << 20
BLOCK = 16
# Qwen3 0.6B geometry, 28 layers, 8 KV heads, width 128, K and V at two bytes.
PAGE = BLOCK * 28 * 8 * 128 * 2 * 2
CONTEXT = 4096
MIN_PAGES = 256
RESERVE = 64*MIB
SLAB = 192
SHARED = 64*MIB
PRIVATE = 12*MIB
BUCKETS = (1,2,4,8)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


@dataclass(frozen=True)
class Cost:
    """Residual budget excludes weights, background users and fixed engine state."""
    name: str = "reference"
    room: int = 1200*MIB
    capture: int = 32_000
    replay: int = 6_700
    eager: int = 9_400
    host_limit: int = 50_000
    release: int = 4_000
    returns_memory: bool = True
    outstanding: int = 16
    certified: bool = True
    mismatch: bool = False

    def __post_init__(self):
        counts = (self.room, self.capture, self.replay, self.eager, self.host_limit, self.release)
        require(all(type(v) is int and v>0 for v in counts) and type(self.outstanding) is int and self.outstanding>0
                and all(type(x) is bool for x in (self.returns_memory,self.certified,self.mismatch)), "invalid simulation envelope")

    @staticmethod
    def prefill(tokens):
        # External median endpoints at 128 and 1024 processed tokens per launch.
        # A complete hit on a 128-token prompt leaves the final 16-token block.
        require(type(tokens) is int and tokens>0,"empty launch")
        return 11_000 + ((tokens-128)*18_400)//896


@dataclass(frozen=True)
class Policy:
    batch: int
    chunk: int
    pages: int
    prefix: bool
    graphs: str

    def __post_init__(self):
        require(self.batch in BUCKETS and self.chunk in (256,1024)
                and self.pages in (MIN_PAGES,MIN_PAGES+SLAB) and type(self.prefix) is bool
                and self.graphs in ("off","fixed","adaptive"),"unknown policy")

    @property
    def key(self):
        return f"b{self.batch}-p{self.chunk}-k{self.pages}-r{int(self.prefix)}-{self.graphs}"


@dataclass(frozen=True)
class Job:
    idx: int
    at: int
    mode: str
    prompt: int
    limit: int
    output: int
    budget: int
    prefix: str = ""
    shared: int = 0
    valid: bool = True
    cancel: int | None = None

    def __post_init__(self):
        require(all(type(v) is int for v in (self.idx,self.at,self.prompt,self.limit,
                self.output,self.shared,self.budget)) and self.idx>=0 and self.at>=0 and self.budget>0
                and 1<=self.output<=self.limit and 1<=self.prompt<=CONTEXT-self.limit
                and 0<=self.shared<=self.prompt and bool(self.shared)==bool(self.prefix)
                and type(self.valid) is bool and (self.cancel is None or
                type(self.cancel) is int and self.cancel>self.at), "invalid request")

    @property
    def blocks(self):
        # Reserve the stated completion limit. The scheduler never sees the
        # future output length or correctness when deciding admission.
        return ceil((self.prompt+self.limit)/BLOCK)

    @property
    def cache_key(self):
        n = min(self.shared,self.prompt-1)//BLOCK
        return (self.prefix,n) if n else None


@dataclass
class Live:
    job: Job
    started: int
    hit: int
    private: int
    left: int
    generated: int = 0
    first: int | None = None
    last: int | None = None


@dataclass
class Cache:
    """Pages inside a preallocated pool. Eviction changes no device byte budget."""
    capacity: int
    enabled: bool
    lru: OrderedDict = field(default_factory=OrderedDict)
    evicted: int = 0

    def used(self,active):
        return sum(k[1] for k in self.lru) + sum(r.private for r in active)

    def acquire(self, job, now, active):
        key = job.cache_key
        hit = key[1] if self.enabled and key in self.lru else 0
        private = job.blocks-hit
        need = self.used(active)+private-self.capacity
        if need>0:
            victims = []
            for candidate, refs in self.lru.items():
                if not refs and candidate!=key:
                    victims.append(candidate)
                    need-=candidate[1]
                    if need<=0:
                        break
            if need>0:
                return None   # Do not destroy other hits on a failed admission.
            for victim in victims:
                del self.lru[victim]
                self.evicted+=victim[1]
        if hit:
            self.lru[key]+=1
            self.lru.move_to_end(key)
        return Live(job,now,hit*BLOCK,private,job.prompt-hit*BLOCK)

    def finish(self, r, cancelled):
        key = r.job.cache_key
        if r.hit:
            require(self.lru.get(key,0)>0, "dangling shared prefix")
            self.lru[key]-=1
        elif not cancelled and self.enabled and key and key not in self.lru:
            # A complete full block group may be retained. A scratch tail
            # or an abandoned prefill can never enter a reusable prefix.
            self.lru[key]=0

    def check(self,active):
        pins = Counter(r.job.cache_key for r in active if r.hit)
        require(all(self.lru.get(k)==n for k,n in pins.items())
                and all(n==pins[k] for k,n in self.lru.items()),"cache owner mismatch")
        require(0<=self.used(active)<=self.capacity,"KV pool overcommit")


def scratch(tokens):
    # Explicit assumption for transient workspace. No logical eviction funds it.
    return 16*MIB + tokens*(MIB//8)


def bucket(size):
    return next(k for k in BUCKETS if size<=k)


@dataclass
class Memory:
    policy: Policy
    cost: Cost
    pages: int = field(init=False)
    graphs: dict = field(default_factory=dict)
    epoch: int = 0
    peak: int = 0
    failures: int = 0
    captures: int = 0
    capture_us: int = 0
    release_us: int = 0
    returned: int = 0
    release_attempted: bool = False
    fault_seen: bool = False

    def __post_init__(self):
        self.pages=self.policy.pages
        self.charge(0)

    @property
    def committed(self):
        return self.pages*PAGE + (SHARED if self.graphs else 0) + PRIVATE*len(self.graphs)

    def charge(self,extra):
        total=self.committed+extra
        require(0<=extra and total+RESERVE<=self.cost.room,"physical capacity exceeded")
        self.peak=max(self.peak,total)

    def device(self):
        sig=Signature("sim-qwen3-bf16","block16","sim","abstract","bf16","dense",
                      (self.policy.batch,self.policy.chunk),(4096+self.epoch*4096,),self.epoch)
        blocks=()
        if self.pages>MIN_PAGES:
            blocks=(Allocation("slab",frozenset(["idle_kv"]),SLAB*PAGE,True,True,0,True),)
        return Device(sig,self.cost.room-self.committed,RESERVE,blocks,observation=self.epoch)

    def prepare(self, demand, active, cache):
        """Only at a drained, empty-cache boundary. No lookahead into a draw."""
        if self.policy.graphs=="off" or active or cache.lru:
            return []
        delays=[]
        candidates=[b for b in BUCKETS if b<=self.policy.batch and b not in self.graphs]
        if self.policy.graphs=="adaptive":
            candidates.sort(key=lambda b:-demand[b])
        for b in candidates:
            marginal=PRIVATE+(0 if self.graphs else SHARED)
            step=Profile(str(b),"capture",self.device().signature,b,self.policy.chunk,
                         self.cost.replay/1000,scratch(self.policy.chunk),0,
                         capture_ms=self.cost.capture/1000,capture_peak=marginal+64*MIB,
                         graph_retained=marginal,graph=str(b),verified=self.cost.certified)
            if not step.verified or self.cost.capture>self.cost.host_limit:
                self.failures+=1
                continue
            need=step.extra_bytes()+RESERVE
            before=self.device()
            if self.policy.graphs=="adaptive":
                saving=(self.cost.eager-self.cost.replay)*demand[b]
                extra=self.cost.release if need>before.free else 0
                if saving<=self.cost.capture+extra:
                    continue
                if (need>before.free and not self.graphs and not self.release_attempted
                        and before.retirement({"idle_kv"})==("slab",)
                        and self.cost.release<=self.cost.host_limit and need<=before.free+SLAB*PAGE):
                    self.release_attempted=True
                    self.release_us+=self.cost.release
                    delays.append(self.cost.release)
                    # Only the new physical observation can increase free memory.
                    self.epoch+=1
                    if self.cost.returns_memory:
                        self.pages=MIN_PAGES
                        cache.capacity=MIN_PAGES
                    self.returned=measured_release(before,self.device())
                    require(self.returned==(SLAB*PAGE if self.cost.returns_memory else 0),"false release")
            if step.signature != self.device().signature:
                # Resize changes the epoch and addresses. The old proposal
                # was never captured. Rebuild it on the observed allocation.
                step=replace(step, signature=self.device().signature)
                need=step.extra_bytes()+RESERVE
            current=self.device()
            if not step.verified or step.signature!=current.signature or need>current.free:
                self.failures+=1
                continue
            self.charge(step.capture_peak)
            self.graphs[b]=replace(step,mode="replay")
            self.captures+=1
            self.capture_us+=self.cost.capture
            delays.append(self.cost.capture)
            self.charge(scratch(self.policy.chunk))
        return delays


def phase(policy, cost, jobs, mem, cache, demand, prime=()):
    """Inject open-loop arrivals, poll at launch fences, and preserve failures."""
    require(mem.cost==cost and mem.policy==policy and not cache.lru and cache.capacity==mem.pages
            and cache.enabled==policy.prefix,"unmatched initial state")
    require(jobs and [r.idx for r in jobs]==list(range(len(jobs))) and
            [r.at for r in jobs]==sorted(r.at for r in jobs),"unscheduled requests")
    active, waiting, final, delays, gaps = [], deque(), {}, [], Counter()
    start=(mem.capture_us,mem.release_us,mem.failures,mem.returned,cache.evicted)
    mem.peak=mem.committed
    pauses=mem.prepare(demand,active,cache)
    prime_pages=sum(n for k,n in prime)
    require(len(set(prime))==len(prime) and prime_pages<=mem.pages,"oversize priming")
    # A common prefix pack is computed serially before warm arrivals,
    # including for arms that discard its contents. No cost is hidden.
    prime_us=0
    for key in prime:
        require(key[0] and 0<key[1]<CONTEXT//BLOCK,"bad prefix")
        # Identical serial preparation launches for all configurations.
        remaining=key[1]*BLOCK+1
        while remaining:
            n=min(256,remaining)
            mem.charge(scratch(n))
            interval=cost.prefill(n)
            require(interval<=cost.host_limit, "priming poll limit exceeded")
            delays.append(interval)
            prime_us+=interval
            remaining-=n
        if cache.enabled:
            cache.lru[key]=0
    now=cursor=0
    calls=Counter()
    interrupts=[]
    highwater=cache.used([])
    histogram=Counter()

    def finish(job, status, at, request=None):
        require(job.idx not in final and at>=job.at,"duplicate or early terminal")
        first=request.first-job.at if request and request.first is not None else None
        queued=(request.started if request else at)-job.at
        if status=="cancelled":
            boundary=("queued" if not request else "decode" if request.generated else
                      "prefill" if request.left<job.prompt-request.hit else "reserved")
            interrupts.append([job.idx,boundary,at-job.cancel])
        if request:
            cache.finish(request,status!="complete")
        final[job.idx]=[status, queued, first, at-job.at,
                        request.hit if request else 0,request.generated if request else 0]

    def arrive(until, inclusive):
        nonlocal cursor
        while cursor<len(jobs) and (jobs[cursor].at<until or inclusive and jobs[cursor].at==until):
            j=jobs[cursor]
            cursor+=1
            # Interruptions in a launch remain pinned until that launch's
            # completion. A client that leaves the pending queue frees its place.
            remove_pending(j.at)
            if len(waiting)+len(active)>=cost.outstanding:
                finish(j,"rejected",j.at)
            else:
                waiting.append(j)

    def remove_pending(at):
        for j in tuple(waiting):
            if j.cancel is not None and j.cancel<=at:
                waiting.remove(j)
                finish(j,"cancelled",j.cancel)

    def tick(dt):
        nonlocal now
        require(0<dt<=cost.host_limit,"poll limit exceeded")
        arrive(now+dt,False)
        delays.append(dt)
        now+=dt
        remove_pending(now)

    for delay in pauses:
        tick(delay)
    while len(final)<len(jobs):
        if not active and not waiting and cursor<len(jobs):
            now=max(now,jobs[cursor].at)
        arrive(now,True)
        remove_pending(now)
        while waiting and len(active)<policy.batch:
            j=waiting[0]
            if j.blocks>mem.pages:
                finish(waiting.popleft(),"capacity",now)
                continue
            r=cache.acquire(j,now,active)
            if r is None:
                break
            waiting.popleft()
            active.append(r)
        cache.check(active)
        highwater=max(highwater,cache.used(active))
        if not active:
            require(not waiting,"admission deadlock")
            continue
        decoding=[r for r in active if not r.left]
        prefill=[r for r in active if r.left]
        # One token per decoder, then FIFO prefill under a total token cap.
        # The emitter for a newly completed prompt is part of prefill.
        used=len(decoding)
        done_prompt=[]
        for r in prefill:
            n=min(r.left,policy.chunk-used)
            used+=n
            r.left-=n
            if not r.left:
                done_prompt.append(r)
            if used==policy.chunk:
                break
        mem.charge(scratch(used))
        if prefill:
            duration=max(cost.prefill(used),cost.eager if decoding else 0)
            calls["prefill"]+=1
            calls["prefill_tokens"]+=used-len(decoding)
        else:
            b=bucket(len(decoding))
            histogram[b]+=1
            graph=mem.graphs.get(b)
            captured=bool(graph and graph.verified and graph.batch==b and graph.mode=="replay"
                          and graph.signature==mem.device().signature)
            if captured and cost.mismatch and not mem.fault_seen:
                # Explicit injected comparison failure. Tentative output was
                # in scratch. Publish neither a token nor a new KV position.
                tick(cost.replay)
                mem.fault_seen=True
                mem.graphs=dict(zip(mem.graphs,fallback(mem.graphs.values(),graph.signature)))
                calls["discarded"]+=1
                captured=False
            if graph and not captured:
                calls["fallback"]+=1
            duration=cost.replay if captured else cost.eager
            calls["replay" if captured else "eager"]+=1
        tick(duration)
        for r in tuple(active):
            if r.job.cancel is not None and r.job.cancel<=now:
                active.remove(r)
                finish(r.job,"cancelled",now,r)
            elif r in decoding or r in done_prompt:
                r.generated+=1
                if r.first is None:
                    r.first=now
                if r.last is not None:
                    gaps[now-r.last]+=1
                r.last=now
                if r.generated==r.job.output:
                    active.remove(r)
                    finish(r.job,"complete",now,r)
        cache.check(active)
    require(not active and not waiting and len(final)==len(jobs),"outstanding live request")
    return dict(rows=[final[i] for i in range(len(jobs))], elapsed=now, peak=mem.peak,
                committed=mem.committed,kv_peak_pages=highwater,prime_us=prime_us,
                poll_max=max(delays,default=0),gaps=gaps,histogram=dict(histogram),
                interrupts=interrupts,fallback=calls["fallback"],discarded=calls["discarded"],
                replay=calls["replay"],eager=calls["eager"],prefills=calls["prefill"],
                processed=calls["prefill_tokens"],capture_us=mem.capture_us-start[0],
                release_us=mem.release_us-start[1],skipped=mem.failures-start[2],
                returned=mem.returned-start[3],evicted=cache.evicted-start[4])
