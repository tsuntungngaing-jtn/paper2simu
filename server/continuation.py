"""Append-only consent to remove a trial-count cap. Never changes a job or clock."""
from . import science_workflow as wf

def authorized(folder,doc,base,rows,contract,limit):
    source=folder/"continue-original.json"
    if not source.is_file() or type(limit) is not int:
        return False
    data=wf.read(source)
    if not (limit>0 and len(rows)>=limit and doc.get("revision",{}).get("authorized") is True
            and base["state"]=="CLOSED" and base["submissions"]==1
            and all(r["state"] in ("CLOSED","FAILED") and r["active_at_close"]==0
                    and r["deadline_ns"]==base["deadline_ns"] and r["first_submit_ns"]==base["first_submit_ns"]
                    and r["operation_id"]==base["operation_id"] and r["correction_contract"]==contract for r in rows)
            and data==dict(action="continue_until_original_deadline",authorized=True,
                    operation=base["operation_id"],contract=contract,prior_limit=limit,
                    first_submit_ns=base["first_submit_ns"],deadline_ns=base["deadline_ns"],
                    prior=[r["input_sha256"] for r in [base]+rows[:limit]],
                    task=wf.digest(doc))
            and wf.read(folder/"correction-contract.json")=={"contract":contract}):
        raise ValueError("continuation does not match original task")
    return True
