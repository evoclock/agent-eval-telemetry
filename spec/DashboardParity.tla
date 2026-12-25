---- MODULE DashboardParity ----
EXTENDS FiniteSets
CONSTANT Features
VARIABLES go, python, cleanGo, cleanPython, checked, benchmarked
vars == <<go, python, cleanGo, cleanPython, checked, benchmarked>>
Init == /\ go = {} /\ python = {} /\ cleanGo = FALSE /\ cleanPython = FALSE /\ checked = FALSE /\ benchmarked = FALSE
AddGo == /\ ~checked /\ \E f \in Features \ go: go' = go \cup {f} /\ UNCHANGED <<python, cleanGo, cleanPython, checked, benchmarked>>
AddPython == /\ ~checked /\ \E f \in Features \ python: python' = python \cup {f} /\ UNCHANGED <<go, cleanGo, cleanPython, checked, benchmarked>>
SanitizeGo == /\ go = Features /\ cleanGo' = TRUE /\ UNCHANGED <<go, python, cleanPython, checked, benchmarked>>
SanitizePython == /\ python = Features /\ cleanPython' = TRUE /\ UNCHANGED <<go, python, cleanGo, checked, benchmarked>>
CheckParity == /\ go = Features /\ python = Features /\ cleanGo /\ cleanPython /\ checked' = TRUE /\ UNCHANGED <<go, python, cleanGo, cleanPython, benchmarked>>
Benchmark == /\ checked /\ benchmarked' = TRUE /\ UNCHANGED <<go, python, cleanGo, cleanPython, checked>>
Next == AddGo \/ AddPython \/ SanitizeGo \/ SanitizePython \/ CheckParity \/ Benchmark
Spec == Init /\ [][Next]_vars
ParityBeforeTiming == benchmarked => (checked /\ go = python /\ go = Features /\ cleanGo /\ cleanPython)
SanitizerBeforeAcceptance == checked => (cleanGo /\ cleanPython)
====
