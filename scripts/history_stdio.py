"""Host-pinned direct history. No dispatch to the solver service."""
import os
import sqlite3
from pathlib import Path
import sys

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from server.native_history import archive, require, sha
from server.managed_workflow import create


class History:
    def __init__(self,profile,pin,output):
        self.profile,self.pin,self.output=profile,pin,output

    def call(self,operation,key,start,*,entry=None):
        try:
            require(key==self.pin and operation=="history-"+key,"wrong history identity")
            if self.output is None:
                from server.comparison_audit import audit
                return dict(audit(self.profile,key),entry=entry or "mcp.workflow_status")
            if not start and not self.output.exists():
                return dict(state="NO_HISTORY_RECEIPT",case_complete=False,new_submissions=0)
            result=archive(self.profile,key,self.output,observe=not start)
            return dict(state=result["state"],cases=list(result["cases"]),new_submissions=0,
                        diagnostic_only=True,case_complete=False,release_authorized=False,
                        receipt_sha256=sha(self.output),entry=entry or "mcp.workflow_status")
        except (sqlite3.Error,AttributeError,OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
            reason = type(exc).__name__+": "+str(exc) if self.output is None else str(exc)
            if exc.__cause__ is not None and self.output is None:
                reason += " ("+str(exc.__cause__)+")"
            return dict(state="HOLD_RECONCILE",reason=reason,case_complete=False,new_submissions=0)


if __name__=="__main__":
    create(History(Path(os.environ["P2S_ENROLLMENT"]),os.environ["P2S_ENROLLMENT_SHA256"],
                   Path(os.environ["P2S_HISTORY_OUTPUT"]) if os.environ["P2S_HISTORY_OUTPUT"] else None)).run(transport="stdio")
