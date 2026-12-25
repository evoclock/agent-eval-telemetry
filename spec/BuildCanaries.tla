---- MODULE BuildCanaries ----
EXTENDS Naturals
VARIABLES phase, stale, drop, override, contaminated, drift, sanitised, red, emitted
vars == <<phase, stale, drop, override, contaminated, drift, sanitised, red, emitted>>
Init == /\ phase = "loaded"
        /\ stale \in BOOLEAN /\ drop \in BOOLEAN /\ override \in BOOLEAN
        /\ contaminated \in BOOLEAN /\ drift \in BOOLEAN
        /\ sanitised = FALSE /\ red = FALSE /\ emitted = FALSE
Check == /\ phase = "loaded"
         /\ phase' = IF (stale \/ drop) /\ ~override THEN "rejected" ELSE "checked"
         /\ red' = (stale \/ drop \/ contaminated \/ drift)
         /\ UNCHANGED <<stale, drop, override, contaminated, drift, sanitised, emitted>>
Sanitise == /\ phase = "checked" /\ phase' = "safe" /\ sanitised' = TRUE
            /\ UNCHANGED <<stale, drop, override, contaminated, drift, red, emitted>>
Emit == /\ phase = "safe" /\ phase' = "done" /\ emitted' = TRUE
        /\ UNCHANGED <<stale, drop, override, contaminated, drift, sanitised, red>>
Done == /\ phase \in {"done", "rejected"} /\ UNCHANGED vars
Next == Check \/ Sanitise \/ Emit \/ Done
Spec == Init /\ [][Next]_vars /\ WF_vars(Check) /\ WF_vars(Sanitise) /\ WF_vars(Emit)
NoUnsafeOutput == emitted => sanitised
RejectPipelineFailure == emitted => (~(stale \/ drop) \/ override)
NoHiddenWarning == phase # "loaded" => (red = (stale \/ drop \/ contaminated \/ drift))
Terminates == <>(phase \in {"done", "rejected"})
====
