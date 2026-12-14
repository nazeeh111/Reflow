"""Task observations follow exact weights. No score is a speed forecast."""
from dataclasses import asdict

from .plan import Workload

TESTED = "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"
OBSERVED_WORKER = "baf0ad6b1e149d443d02f2a91cdcc9f167f3326f8ef33d5d309d3cb4eea80128"
ORDERED = "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"
PROBES = {
    TESTED: ("qwen35-4b-v3", "CPU files 5/6 and 2/3. Code diagnosis 0/32 in the worker comparison."),
    ORDERED:
        ("magnitude-unguided", "At 32K context a CPU trial missed ordered calls on all three APIs."),
    "9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031":
        ("llama-ticket-attempts", "Earlier CPU test could not verify the required file reads."),
    "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223":
        ("qwen35-2b-attempts", "Earlier CPU trial passed 1 of 6 file tasks under an older grader."),
}


def observation(sha):
    if sha not in PROBES:
        return None
    source, summary = PROBES[sha]
    info = dict(summary=summary, scope="Linux CPU sample, 32768 context, one request",
                source=f"evidence/agent/{source}.jsonl")
    if sha == TESTED:
        info.update(engine="magnitude", observed_worker_sha256=OBSERVED_WORKER)
        info["code_diagnosis"] = dict(correct=0, offers=32, source="docs/code-tasks.md",
                                      scope="Stock versus Reflow trial, Reflow arm only, cold and warm, failures retained")
    return info


def tested_tool_profile(spec, work, device):
    """Enable the measured instruction change only on its pinned CPU workload."""
    return (device=="cpu" and spec.get("engine")=="magnitude" and spec.get("sha256")==ORDERED
            and (work.context,work.concurrency,work.prefill)==(4096,1,256))


def tool_observation(spec, work, device):
    """A task-specific compatibility observation, independent of Codex and fit."""
    if (device!="cpu" or spec["sha256"]!=ORDERED or spec["engine"] not in ("magnitude","llama")
            or (work.context,work.concurrency,work.prefill)!=(4096,1,256)):
        return None
    if tested_tool_profile(spec,work,device):
        return dict(summary="Linux CPU passed both panels. Mac and Windows missed calls in early builds.",
                    engine="magnitude",first_pass=[18,18],requests_per_job=18,distinct_prompts=12,
                    scope="Required two-call lookups in Linux CPU research builds. No speed or Codex claim.",
                    source="docs/tool-instruction.md",platform_checks="docs/platform.md")
    summary = "Portable CPU passed two-call checks on Linux. No Codex file trial."
    return dict(summary=summary,engine=spec["engine"],first_pass=[18,18],
                requests_per_job=18,distinct_prompts=11,
                scope="Required two-call lookups on two Linux CPU hosts. No speed or Codex claim.",
                source="docs/tool-choice.md")


def compare(plans, work: Workload, device):
    """Suggest a model only for the observed engine and matching CPU workload."""
    choices = []
    for plan in plans:
        choices.append({k:plan.get(k) for k in (
            "name","engine","sha256","license","fit","reasons","ram_needed","vram_needed","disk_needed",
            "estimated_slot_limit","agent_observation","tool_observation","calibration")})
    matched = (device == "cpu" and work.context == 32768 and work.concurrency == 1 and work.prefill == 256)
    # Before download, only historical evidence for a model and engine is
    # available. Do not transfer it to another worker or a different workload.
    candidate = next((p["name"] for p in plans if matched and p.get("fit") == "likely"
                      and p.get("device") == device and p.get("workload") == asdict(work)
                      and p.get("sha256") == TESTED and p.get("engine") == "magnitude"
                      and p.get("worker_sha256", OBSERVED_WORKER) == OBSERVED_WORKER
                      and p.get("agent_observation") == observation(TESTED)), None)
    return dict(device=device, workload=plans[0]["workload"], models=choices,
                codex_candidate=candidate,
                basis=("Fits the memory estimate. Earlier Magnitude CPU file tasks had mixed results and the worker comparison had no exact code diagnoses."
                       if candidate else "No applicable Codex sample for this worker, workload and capacity."),
                limits="Historical Linux CPU samples used different checks. Your local worker can differ. No model ranking or serving gain is established.")
