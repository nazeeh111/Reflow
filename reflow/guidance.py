"""Task observations follow exact weights. No score is a speed forecast."""
from .plan import Workload

TESTED = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"
ORDERED = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"
PROBES = {
    TESTED: ("qwen35-4b-v3", "CPU file tasks passed 5/6 in one trial and 2/3 in a separate check."),
    ORDERED:
        ("magnitude-unguided", "CPU test missed the ordered tool calls on all three APIs."),
    "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031":
        ("llama-ticket-attempts", "Earlier CPU test could not verify the required file reads."),
    "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223":
        ("qwen35-2b-attempts", "Earlier CPU trial passed 1 of 6 file tasks under an older grader."),
}


def observation(sha):
    if sha not in PROBES:
        return None
    source, summary = PROBES[sha]
    return dict(summary=summary, scope="Linux CPU sample, 32768 context, one request",
                source=f"evidence/agent/{source}.jsonl")


def tool_observation(spec, work, device):
    """A task-specific compatibility observation, independent of Codex and fit."""
    if (device!="cpu" or spec["sha256"]!=ORDERED or spec["engine"] not in ("magnitude","llama")
            or (work.context,work.concurrency,work.prefill)!=(4096,1,256)):
        return None
    portable = spec["engine"]=="llama"
    summary = ("Portable CPU passed the two-call test. No Codex file trial." if portable else
               "Magnitude missed the second call. Check Portable CPU.")
    return dict(summary=summary,engine=spec["engine"],first_pass=[18,18] if portable else [0,0],
                requests_per_job=18,distinct_prompts=11,
                scope="Required two-call lookups on two Linux CPU hosts. No speed or Codex claim.",
                source="docs/tool-choice.md")


def compare(plans, work: Workload, device):
    """Only suggest the tested setup if it fits. Never choose a substitute."""
    choices = []
    for plan in plans:
        choices.append({k:plan.get(k) for k in (
            "name","engine","sha256","license","fit","reasons","ram_needed","vram_needed","disk_needed",
            "estimated_slot_limit","agent_observation","tool_observation","calibration")})
    matched = (device == "cpu" and work.context == 32768 and work.concurrency == 1 and work.prefill == 256)
    candidate = next((v["name"] for v in choices if matched and v["fit"] == "likely"
                      and v["sha256"] == TESTED), None)
    return dict(device=device, workload=plans[0]["workload"], models=choices,
                codex_candidate=candidate,
                basis=("Fits the memory estimate and passed disconnected CPU file tasks at these settings."
                       if candidate else "No tested Codex configuration matches both workload and capacity."),
                limits="Small CPU samples used different checks. No model ranking or serving gain is established.")
