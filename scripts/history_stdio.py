"""Host-pinned direct history. No dispatch to the solver service."""
import os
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
            if not start and not self.output.exists():
                return dict(state="NO_HISTORY_RECEIPT",case_complete=False,new_submissions=0)
            result=archive(self.profile,key,self.output,observe=not start)
            return dict(state=result["state"],cases=list(result["cases"]),new_submissions=0,
                        diagnostic_only=True,case_complete=False,release_authorized=False,
                        receipt_sha256=sha(self.output),entry=entry or "mcp.workflow_status")
        except (OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
            return dict(state="HOLD_RECONCILE",reason=str(exc),case_complete=False,new_submissions=0)


if __name__=="__main__":
    create(History(Path(os.environ["P2S_ENROLLMENT"]),os.environ["P2S_ENROLLMENT_SHA256"],
                   Path(os.environ["P2S_HISTORY_OUTPUT"]))).run(transport="stdio")
