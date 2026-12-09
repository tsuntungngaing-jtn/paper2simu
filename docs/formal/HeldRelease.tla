---- MODULE HeldRelease ----
EXTENDS Naturals, TLC
CONSTANT CommitAfterCheck
VARIABLE s
Init == \E available \in BOOLEAN: s = [phase |-> "LAUNCHING", worker |-> "HELD", clock |-> "reserve",
             timer |-> FALSE, checked |-> FALSE, denied |-> FALSE, fenced |-> FALSE,
             proof |-> "none", next |-> FALSE, good |-> TRUE, eligible |-> TRUE,
             proofAvailable |-> available]
Arm == /\ s.worker = "HELD" /\ ~s.timer
       /\ s' = [s EXCEPT !.timer = TRUE,
                 !.phase = IF CommitAfterCheck THEN "LAUNCHING" ELSE "RUNNING"]
Check == /\ s.timer /\ ~s.checked /\ ~s.denied /\ s.worker = "HELD"
         /\ s' = [s EXCEPT !.checked = TRUE]
Deny == /\ s.timer /\ ~s.checked /\ ~s.denied /\ s.worker = "HELD"
        /\ s' = [s EXCEPT !.denied = TRUE, !.good = FALSE]
Commit == /\ s.checked /\ s.phase = "LAUNCHING" /\ s.worker = "HELD"
          /\ s' = [s EXCEPT !.phase = "RUNNING"]
Send == /\ s.checked /\ s.phase = "RUNNING" /\ s.worker = "HELD"
        /\ s' = [s EXCEPT !.worker = "RELEASED"]
Ack == /\ s.worker = "RELEASED"
       /\ s' = [s EXCEPT !.worker = "CALL", !.clock = "ack"]
Return == /\ s.worker = "CALL"
          /\ s' = [s EXCEPT !.worker = "RETURNED", !.clock = "end"]
Exit == /\ s.worker = "RETURNED" /\ s.proof = "none"
        /\ s' = [s EXCEPT !.proof = "exit"]
Lose == /\ s.phase = "RUNNING" /\ s.worker \in {"HELD","RELEASED","CALL"}
        /\ s' = [s EXCEPT !.worker = "UNKNOWN", !.good = FALSE]
\* A positive independent proof is available in the explicitly denied-before-send scenario.
Fence == /\ s.denied /\ s.proofAvailable /\ ~s.fenced
         /\ s' = [s EXCEPT !.fenced = TRUE, !.worker = "EXITED"]
Never == /\ s.denied /\ s.fenced /\ s.proof = "none" /\ s.phase = "LAUNCHING"
         /\ s' = [s EXCEPT !.proof = "never"]
Settle == /\ s.clock \in {"end","reserve"} /\ s.proof # "none"
          /\ s' = [s EXCEPT !.clock = "terminal"]
Release == /\ s.clock = "terminal" /\ s.phase # "FREE"
           /\ s' = [s EXCEPT !.phase = "FREE"]
Expire == /\ s.eligible /\ ~s.next
          /\ s' = [s EXCEPT !.eligible = FALSE, !.good = FALSE]
NextRequest == /\ s.phase = "FREE" /\ s.eligible /\ ~s.next
               /\ s' = [s EXCEPT !.next = TRUE]
Step == Arm \/ Check \/ Deny \/ Commit \/ Send \/ Ack \/ Return \/ Exit \/ Lose
        \/ Fence \/ Never \/ Settle \/ Release \/ NextRequest \/ Expire
Spec == Init /\ [][Step]_s
        /\ WF_s(Arm) /\ WF_s(Check) /\ WF_s(Commit) /\ WF_s(Send) /\ WF_s(Ack)
        /\ WF_s(Return) /\ WF_s(Exit) /\ WF_s(Fence) /\ WF_s(Never)
        /\ WF_s(Settle) /\ WF_s(Release) /\ WF_s(NextRequest)
Safe == s.phase = "FREE" => s.clock = "terminal" /\
        (s.proof = "exit" \/ (s.proof = "never" /\ s.fenced /\ s.denied))
UnknownHeld == s.worker = "UNKNOWN" => s.phase # "FREE"
DeniedProgress == (s.denied /\ s.proofAvailable) ~> (s.phase = "FREE")
NextEligible == ([]s.eligible) => ((s.phase = "FREE") ~> s.next)
QuiescentOK == (~ENABLED Step) => (s.next \/ s.phase = "FREE" \/ s.worker = "UNKNOWN"
                                   \/ (s.denied /\ ~s.proofAvailable))
HealthyProgress == ([]s.good) => <>s.next
====
