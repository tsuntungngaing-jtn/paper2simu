---- MODULE EDR009Audit ----
EXTENDS TLC
CONSTANT AUTO_REVIEW
VARIABLE phase

Init == phase = "REGISTERED"
Fixture == /\ phase = "REGISTERED"
           /\ phase' = "FIXTURE_COMPLETE"
Review == /\ AUTO_REVIEW
          /\ phase = "FIXTURE_COMPLETE"
          /\ phase' = "REVIEWED"
Solve == /\ phase = "REVIEWED"
         /\ phase' = "DONE"
Next == Fixture \/ Review \/ Solve
Spec == Init /\ [][Next]_phase
             /\ WF_phase(Fixture)
             /\ WF_phase(Review)
             /\ WF_phase(Solve)
Completion == <> (phase = "DONE")
====
