----------------------------- MODULE Ownership -----------------------------
EXTENDS Naturals, FiniteSets

(*
Two logical owners share a physical slab of four units. Both clients may
cancel in either order. The launch can complete before or after either close.
Only an observed physical return adds to the budget. A second launch needs
a validated result and the same address epoch as its capture.
*)
CONSTANT Fault
VARIABLES live, owners, flying, stage, spare, credited, epoch, verdict
vars == <<live, owners, flying, stage, spare, credited, epoch, verdict>>

Users == {1, 2}
Init ==
    /\ live = Users /\ owners = Users /\ flying = TRUE
    /\ stage = "running" /\ spare \in {3, 4} /\ credited = FALSE
    /\ epoch = 0 /\ verdict = "unchecked"

Stop(i) ==
    /\ stage = "running" /\ i \in live
    /\ live' = live \ {i}
    /\ UNCHANGED <<owners, flying, stage, spare, credited, epoch, verdict>>

Forget(i) ==
    /\ stage = "running" /\ i \in owners /\ (i \notin live \/ Fault = "live")
    /\ owners' = owners \ {i}
    /\ UNCHANGED <<live, flying, stage, spare, credited, epoch, verdict>>

Fence ==
    /\ stage = "running" /\ flying /\ flying' = FALSE
    /\ UNCHANGED <<live, owners, stage, spare, credited, epoch, verdict>>

Release ==
    /\ stage = "running" /\ live = {}
    /\ (owners = {} \/ (Fault = "alias" /\ Cardinality(owners) = 1))
    /\ (~flying \/ Fault = "fence")
    /\ stage' = "returning" /\ credited' = (Fault = "logical")
    /\ UNCHANGED <<live, owners, flying, spare, epoch, verdict>>

Observe ==
    /\ stage = "returning"
    /\ stage' = "idle" /\ credited' = TRUE
    /\ UNCHANGED <<live, owners, flying, spare, epoch, verdict>>

\* Keep two units for the display. Peak is 1 KV + max(5 capture, 2 kept + 1 scratch).
CanCapture == spare + 4 >= 2 + (IF Fault = "peak" THEN 4 ELSE 6)
Capture ==
    /\ stage = "idle" /\ credited /\ CanCapture
    /\ stage' = "testing"
    /\ UNCHANGED <<live, owners, flying, spare, credited, epoch, verdict>>

Skip ==
    /\ stage = "idle" /\ ~CanCapture /\ stage' = "fallback"
    /\ UNCHANGED <<live, owners, flying, spare, credited, epoch, verdict>>

Validate ==
    /\ stage = "testing" /\ verdict' \in {"match", "different"}
    /\ stage' = "checked"
    /\ UNCHANGED <<live, owners, flying, spare, credited, epoch>>

Relocate ==
    /\ stage = "checked" /\ epoch = 0 /\ epoch' = 1
    /\ UNCHANGED <<live, owners, flying, stage, spare, credited, verdict>>

Dispatch ==
    /\ stage = "checked"
    /\ stage' = IF (epoch = 0 \/ Fault = "epoch") /\ (verdict = "match" \/ Fault = "numeric")
                THEN "replayed" ELSE "fallback"
    /\ UNCHANGED <<live, owners, flying, spare, credited, epoch, verdict>>

Done == stage \in {"replayed", "fallback"} /\ UNCHANGED vars
Next == Stop(1) \/ Stop(2) \/ Forget(1) \/ Forget(2) \/ Fence \/ Release \/ Observe
        \/ Capture \/ Skip \/ Validate \/ Relocate \/ Dispatch \/ Done

LiveHasBacking == live \subseteq owners
SafeRelease == stage = "running" \/ (owners = {} /\ live = {} /\ ~flying)
ObservedReturn == credited = (stage \notin {"running", "returning"})
PeakFits == stage \notin {"testing", "checked", "replayed"} \/ spare + 4 >= 8
ValidReplay == stage # "replayed" \/ (epoch = 0 /\ verdict = "match")
=============================================================================
