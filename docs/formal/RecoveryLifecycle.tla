---- MODULE RecoveryLifecycle ----
EXTENDS TLC
VARIABLE s
Init == s = [phase |-> "RESERVED", native |-> "NOT_STARTED",
             started |-> FALSE, fenced |-> FALSE, proof |-> "NONE",
             clock |-> "PENDING", science |-> "NOT_EVALUATED",
             eligible |-> TRUE, nextSubmitted |-> FALSE]
PreStart == s.phase \in {"RESERVED","LAUNCHING"}
Active == s.phase \in {"RUNNING","STOPPING"}
Prepare == /\ s.phase = "RESERVED" /\ ~s.fenced
           /\ s' = [s EXCEPT !.phase = "LAUNCHING"]
Start == /\ s.phase = "LAUNCHING" /\ ~s.fenced /\ s.eligible
         /\ s' = [s EXCEPT !.phase = "RUNNING", !.native = "RUNNING", !.started = TRUE]
Fence == /\ PreStart /\ ~s.fenced
         /\ s' = [s EXCEPT !.fenced = TRUE]
ObserveNeverStarted == /\ PreStart /\ s.fenced /\ ~s.started
                        /\ s.native = "NOT_STARTED" /\ s.proof = "NONE"
                        /\ s' = [s EXCEPT !.proof = "NEVER_STARTED"]
Stop == /\ s.phase = "RUNNING" /\ s.native = "RUNNING"
        /\ s' = [s EXCEPT !.phase = "STOPPING"]
Disconnect == /\ Active /\ s.native = "RUNNING"
              /\ s' = [s EXCEPT !.native = "UNKNOWN"]
\* Actual terminal observation is an external event, never inferred from
\* disconnect, elapsed time or result failure. It may never arrive.
ObserveTerminal == /\ Active /\ s.started /\ s.native \in {"RUNNING","UNKNOWN"}
                   /\ s' = [s EXCEPT !.native = "EXITED", !.proof = "TERMINAL"]
Settle == /\ s.proof # "NONE" /\ s.clock = "PENDING"
          /\ s' = [s EXCEPT !.clock = s.proof]
Release == /\ s.phase # "RELEASED" /\ s.proof # "NONE" /\ s.clock = s.proof
           /\ s' = [s EXCEPT !.phase = "RELEASED"]
Evaluate == /\ s.started /\ s.native = "EXITED" /\ s.science = "NOT_EVALUATED"
            /\ \E verdict \in {"PASS","FAIL"}: s' = [s EXCEPT !.science = verdict]
Expire == /\ s.eligible /\ s' = [s EXCEPT !.eligible = FALSE]
SubmitNext == /\ s.phase = "RELEASED" /\ s.eligible /\ ~s.nextSubmitted
              /\ s' = [s EXCEPT !.nextSubmitted = TRUE]
Next == Prepare \/ Start \/ Fence \/ ObserveNeverStarted \/ Stop \/ Disconnect
        \/ ObserveTerminal \/ Settle \/ Release \/ Evaluate \/ Expire \/ SubmitNext
Spec == Init /\ [][Next]_s /\ WF_s(ObserveNeverStarted) /\ WF_s(Settle)
        /\ WF_s(Release) /\ WF_s(SubmitNext)
TypeOK == /\ s.phase \in {"RESERVED","LAUNCHING","RUNNING","STOPPING","RELEASED"}
          /\ s.native \in {"NOT_STARTED","RUNNING","UNKNOWN","EXITED"}
          /\ s.proof \in {"NONE","NEVER_STARTED","TERMINAL"}
          /\ s.clock \in {"PENDING","NEVER_STARTED","TERMINAL"}
          /\ s.science \in {"NOT_EVALUATED","PASS","FAIL"}
          /\ s.started \in BOOLEAN /\ s.fenced \in BOOLEAN
          /\ s.eligible \in BOOLEAN /\ s.nextSubmitted \in BOOLEAN
SafeRelease == s.phase = "RELEASED" =>
   ((s.proof = "NEVER_STARTED" /\ s.fenced /\ ~s.started /\ s.native = "NOT_STARTED"
      /\ s.clock = "NEVER_STARTED")
    \/ (s.proof = "TERMINAL" /\ s.started /\ s.native = "EXITED" /\ s.clock = "TERMINAL"))
NoDuplicate == s.nextSubmitted => s.phase = "RELEASED"
ScienceSeparate == s.science # "NOT_EVALUATED" => (s.started /\ s.native = "EXITED")
NoFalseStart == s.fenced => ~s.started
EvidenceProgress == (PreStart /\ s.fenced) ~> (s.phase = "RELEASED")
SettlementProgress == (s.proof # "NONE") ~> (s.phase = "RELEASED")
\* Expiry is not submission. The property assumes continuing eligibility.
NextProgress == ([]s.eligible) => ((s.phase = "RELEASED") ~> s.nextSubmitted)
====
