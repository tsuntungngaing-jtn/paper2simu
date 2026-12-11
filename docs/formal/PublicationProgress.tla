---- MODULE PublicationProgress ----
EXTENDS Integers, TLC
VARIABLE s
\* This is the authorization publication subchain, not Windows isolation or ST-004.
\* Independent ALLOW/DENY, valid enrollment, finite storage faults, and fair
\* processing are environment assumptions; no role bootstrap is needed for readback.
Init == \E decision \in {"ALLOW", "DENY"}:
    s = [decision |-> decision, reviewed |-> FALSE, issued |-> 0,
         primary |-> FALSE, archive |-> FALSE, requested |-> FALSE,
         ready |-> FALSE, faults |-> 2, valid |-> TRUE, budget |-> 14400]
Review == /\ s.valid /\ s.decision = "ALLOW" /\ ~s.reviewed
          /\ s' = [s EXCEPT !.reviewed = TRUE]
Issue == /\ s.valid /\ s.reviewed /\ s.issued = 0
         /\ s' = [s EXCEPT !.issued = 1, !.primary = TRUE, !.archive = TRUE]
ReadOriginal == /\ s.valid /\ s.primary /\ ~s.ready
                /\ s' = [s EXCEPT !.ready = TRUE, !.requested = FALSE]
RequestRestore == /\ s.valid /\ ~s.primary /\ s.archive /\ ~s.requested
                  /\ s' = [s EXCEPT !.requested = TRUE]
Restore == /\ s.valid /\ s.requested /\ s.archive /\ ~s.primary
           /\ s' = [s EXCEPT !.primary = TRUE, !.requested = FALSE]
LosePrimary == /\ s.faults > 0 /\ s.primary
               /\ s' = [s EXCEPT !.primary = FALSE, !.ready = FALSE, !.faults = @-1]
LoseArchive == /\ s.faults > 0 /\ s.archive
               /\ s' = [s EXCEPT !.archive = FALSE, !.faults = @-1]
Revoke == /\ s.valid
          /\ s' = [s EXCEPT !.valid = FALSE, !.ready = FALSE, !.requested = FALSE]
Next == Review \/ Issue \/ ReadOriginal \/ RequestRestore \/ Restore
        \/ LosePrimary \/ LoseArchive \/ Revoke
Spec == Init /\ [][Next]_s /\ WF_s(Review) /\ WF_s(Issue)
        /\ WF_s(ReadOriginal) /\ WF_s(RequestRestore) /\ WF_s(Restore)
TypeOK == /\ s.decision \in {"ALLOW","DENY"} /\ s.issued \in 0..1
          /\ s.faults \in 0..2 /\ s.budget = 14400
          /\ s.reviewed \in BOOLEAN /\ s.primary \in BOOLEAN /\ s.archive \in BOOLEAN
          /\ s.requested \in BOOLEAN /\ s.ready \in BOOLEAN /\ s.valid \in BOOLEAN
OriginalOnly == (s.primary \/ s.archive \/ s.ready) => s.issued = 1
IndependentDecision == s.issued = 1 => (s.reviewed /\ s.decision = "ALLOW")
ReadyValid == s.ready => (s.primary /\ s.valid)
Recoverable == s.valid /\ s.decision = "ALLOW" /\ (s.issued = 0 \/ s.primary \/ s.archive)
\* Unlike departure-from-HOLD, this requires an actual published/readable original.
\* If enrollment remains valid and the original is recoverable, finite faults
\* cannot prevent eventual sustained readiness. Revocation/loss is not success.
LawfulProgress == (<>[]Recoverable) => (<>[]s.ready)
NoReissue == [][s.issued = 1 => s'.issued = 1]_s
NoBudgetReset == [][s'.budget = s.budget]_s
====
