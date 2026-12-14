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
        return dict(summary="Linux sometimes missed a second call. Mac and Windows also missed calls.",
                    engine="magnitude",first_pass=[18,18],requests_per_job=18,distinct_prompts=12,
                    scope="Required two-call lookups in Linux CPU research builds. No speed or Codex claim.",
                    source="docs/tool-instruction.md",platform_checks="docs/repeat.md",linux_checks="docs/linux-calls.md")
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
            "estimated_context_limit","ram_margin","vram_margin","disk_margin",
            "name","engine","sha256","license","fit","reasons","ram_needed","vram_needed","disk_needed",
            "estimated_slot_limit","engine_prefill_limit","worker_sha256","agent_observation","tool_observation","calibration")})
    matched = (device == "cpu" and work.context == 32768 and work.concurrency == 1 and work.prefill == 256)
    profile = next((p for p in plans if matched and p.get("fit")=="likely"
                    and p.get("device")==device and p.get("workload")==asdict(work)
                    and p.get("sha256")==TESTED and p.get("engine")=="magnitude"
                    and p.get("agent_observation")==observation(TESTED)),None)
    if profile is None:
        status="not-applicable"
        basis="No applicable Codex sample for this workload and capacity."
    elif "worker_sha256" not in profile:
        status="not-installed"
        basis="Pre-installation suggestion based on a historical Linux CPU sample. The worker is absent."
    elif not profile["worker_sha256"]:
        status="unreadable"
        basis="The installed worker could not be verified. Use the fit estimate separately."
    elif profile["worker_sha256"]!=OBSERVED_WORKER:
        status="different"
        basis="The installed worker differs from the earlier Codex file trial. Use the fit estimate separately."
    else:
        status="matched"
        basis="The installed worker matches the earlier Linux CPU file trial. Results were mixed."
    return dict(device=device,workload=plans[0]["workload"],models=choices,
                codex_candidate=profile["name"] if status in ("not-installed","matched") else None,
                worker_check=status,basis=basis,
                limits="The original worker comparison had no exact code diagnoses. No model ranking or serving gain is established.")


# Only these two worker binaries were tested with this instruction.
REPEAT_HINT = "You may call the same function multiple times. Make every requested call."
REPEAT_WORKERS = {
    "darwin":"104b7a79bd202573a1b48a1a6d0c39ea2f939ab941a8773a877b3328807451b1",
    "win32":"0b8dd11ccb559c30306d98c77e1970d9815b7017b6ebec4794578beac2875e6a",
}


def repeat_profile(platform, worker, info, workload, device):
    return bool(worker and REPEAT_WORKERS.get(platform)==worker and tested_tool_profile(info,workload,device))


LINUX_WORKER = "eaf95385f8f8edd141a0f5157cfd223534be36c18e905e510a4fcf0f6abcc10f"
SEPARATE_HINT = "Each call handles one input. Return all required function calls in order in this response."


def tool_hint(platform, worker, info, workload, device, *, threads=None, batch_threads=None, tuning_seconds=None):
    """Select a tested instruction by worker identity and launch options only."""
    if repeat_profile(platform, worker, info, workload, device):
        return "repeat"
    if (platform == "linux" and worker == LINUX_WORKER and tested_tool_profile(info, workload, device)
            and threads is None and batch_threads is None and type(tuning_seconds) is int and tuning_seconds == 2):
        return "separate"
    return None


def repeat_turn(path, obj, *, variant="repeat"):
    """Add a fixed template to a short, mandatory, single-integer function request.

    The gateway checks the original byte bound. No question or answer inspection.
    Leave unknown fields, opt-outs and instructions supplied by callers alone.
    """
    if variant not in ("repeat", "separate"):
        return None
    instruction = SEPARATE_HINT if variant == "separate" else REPEAT_HINT
    tools=obj.get("tools")
    if (obj.get("stream") is not True or type(obj.get("temperature")) not in (int,float)
            or obj["temperature"]!=0 or obj.get("parallel_tool_calls",True) is not True
            or not isinstance(tools,list) or len(tools)!=1 or not isinstance(tools[0],dict)):
        return None
    path=path.removeprefix("/anthropic")
    choice=obj.get("tool_choice")
    allowed={"model","tools","tool_choice","temperature","stream","cache_salt","parallel_tool_calls"}
    tool=tools[0]
    nested=path=="/v1/chat/completions"
    msg=path in ("/v1/messages","/v1/messages/count_tokens")
    if nested:
        if set(tool)!={"type","function"} or tool["type"]!="function" or not isinstance(tool["function"],dict):
            return None
        tool=tool["function"]
    field="input_schema" if msg else "parameters"
    if (not isinstance(tool.get("name"),str) or not tool["name"] or
            not set(tool)<={"name","description",field,"type"} or
            not isinstance(tool.get("description",""),str)):
        return None
    schema=tool.get(field)
    keys=schema.get("required") if isinstance(schema,dict) else None
    if (not isinstance(keys,list) or len(keys)!=1 or not isinstance(keys[0],str) or not keys[0]
            or schema.get("additionalProperties") is not False
            or schema!={"type":"object","additionalProperties":False,"required":keys,
                        "properties":{keys[0]:{"type":"integer"}}}):
        return None
    limit=obj.get("max_output_tokens" if path=="/v1/responses" else "max_tokens")
    if type(limit) is not int or limit!=128:
        return None
    if path=="/v1/responses":
        if (set(obj)<=allowed|{"input","max_output_tokens","reasoning","store"}
                and tool.get("type")=="function" and choice=="required" and obj.get("store",False) is False
                and obj.get("reasoning")=={"effort":"none"}
                and isinstance(obj.get("input"),str) and obj["input"].strip()):
            return dict(obj,instructions=instruction)
        return None
    messages=obj.get("messages")
    if (not isinstance(messages,list) or len(messages)!=1 or not isinstance(messages[0],dict)
            or set(messages[0])!={"role","content"} or messages[0]["role"]!="user"
            or not isinstance(messages[0]["content"],str) or not messages[0]["content"].strip()
            or "type" in tool):
        return None
    allowed.update(("max_tokens","messages"))
    if (nested and set(obj)<=allowed|{"enable_thinking"} and obj.get("enable_thinking") is False
            and choice=="required"):
        return dict(obj,messages=[dict(role="system",content=instruction),*messages])
    if (msg and set(obj)<=allowed|{"thinking"} and obj.get("thinking")=={"type":"disabled"}
            and choice=={"type":"tool","name":tool["name"]}):
        return dict(obj,system=instruction)
    return None
