---- MODULE Publication ----
EXTENDS Naturals, FiniteSets
VARIABLES phase, transcriptEnabled, textClean, messages, selected, points, rendered
vars == <<phase, transcriptEnabled, textClean, messages, selected, points, rendered>>
Init == /\ phase = "read" /\ transcriptEnabled \in BOOLEAN
        /\ textClean = FALSE /\ messages = {} /\ selected = {1,2}
        /\ points = {} /\ rendered = {}
Sanitize == /\ phase = "read" /\ phase' = "safe" /\ textClean' = TRUE
            /\ messages' = IF transcriptEnabled THEN {1,2} ELSE {}
            /\ UNCHANGED <<transcriptEnabled, selected, points, rendered>>
Pack == /\ phase = "safe" /\ phase' = "packed" /\ points' = {1,2}
        /\ UNCHANGED <<transcriptEnabled, textClean, messages, selected, rendered>>
Emit == /\ phase = "packed" /\ phase' = "emitted" /\ rendered' = selected
        /\ UNCHANGED <<transcriptEnabled, textClean, messages, selected, points>>
Filter == /\ phase = "emitted" /\ selected' \in SUBSET {1,2}
          /\ rendered' = selected'
          /\ UNCHANGED <<phase, transcriptEnabled, textClean, messages, points>>
Next == Sanitize \/ Pack \/ Emit \/ Filter
Spec == Init /\ [][Next]_vars
NoRawText == phase # "read" => textClean
NoTranscriptLeak == ~transcriptEnabled => messages = {}
SliceConsistent == phase = "emitted" => rendered = selected
BoundedSwarm == Cardinality(points) <= 2
====
