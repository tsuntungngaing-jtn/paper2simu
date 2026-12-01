"""Task-bounded autonomous reviewer service policy for the A04 fixture.
Protected host policy, independently enrolled service keys and actual reviewer
peer observations are prerequisites. Not a general production grant issuer.
"""
import base64
import time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from .a04_signed_build import SCOPE, PEER, ACTIONS, ID, HASH, SID, check, save_target, _json_clone
from .historical_evidence import canonical
from .review_authority import content_digest

KINDS={"A05":"native_a04_endpoint_isolation","A07":"native_a04_write_grant"}
MODES={"UNATTENDED","SUPERVISED","HUMAN_REQUIRED"}
POLICY={"execution_mode","human_hold","resource_id","endpoint_id","case_id","provider_sha256",
        "plan_sha256","plan_revision","output_root","a04_peer","reviewer_sids","service_sids",
        "principals","models","expires_ns","max_grant_ns"}
MAX_GRANT_NS=300_000_000_000

def validate_policy(policy):
    check(isinstance(policy,dict) and set(policy)==POLICY,"exact protected task policy required")
    check(policy["execution_mode"] in MODES and type(policy["human_hold"]) is bool,"invalid execution mode/hold")
    check(all(isinstance(policy[k],str) and policy[k].strip() for k in
          ("resource_id","endpoint_id","case_id","plan_revision","output_root")),"task binding missing")
    check(all(isinstance(policy[k],str) and HASH.fullmatch(policy[k]) for k in
          ("provider_sha256","plan_sha256")),"provider/plan digest missing")
    check(type(policy["expires_ns"]) is int and type(policy["max_grant_ns"]) is int and
          0<policy["max_grant_ns"]<=MAX_GRANT_NS,"bounded grant lifetime required")
    peer=policy["a04_peer"]
    check(isinstance(peer,dict) and set(peer)==PEER and peer["role"]=="A04" and
          peer["endpoint_id"]==policy["endpoint_id"] and isinstance(peer["sid"],str) and SID.fullmatch(peer["sid"]) and
          type(peer["pid"]) is int and peer["pid"]>0 and type(peer["birth_ns"]) is int and peer["birth_ns"]>0 and
          all(isinstance(peer[k],str) and peer[k].strip() for k in ("worker_id","session_id")),"actual enrolled A04 binding required")
    sids=[peer["sid"]]
    for key in ("reviewer_sids","service_sids","principals"):
        v=policy[key]
        check(isinstance(v,dict) and set(v)==set(KINDS) and all(isinstance(x,str) and x.strip() for x in v.values())
              and len(set(v.values()))==2,"distinct enrolled reviewers required")
        if key!="principals":
            check(all(SID.fullmatch(x) for x in v.values()),"actual separate SID required")
            sids.extend(v.values())
    check(len(set(sids))==len(sids),"writer, reviewers and signing services must have separate OS identities")
    check(isinstance(policy["models"],dict) and bool(policy["models"]),"bounded fixture model inventory required")
    for name,model in policy["models"].items():
        check(isinstance(name,str) and ID.fullmatch(name) and isinstance(model,dict) and
              set(model)=={"create_name","parameters","save_paths"} and isinstance(model["create_name"],str)
              and ID.fullmatch(model["create_name"]),"invalid approved model")
        check(isinstance(model["parameters"],dict) and all(isinstance(k,str) and ID.fullmatch(k)
              and isinstance(v,list) and v and all(isinstance(x,str) and 0<len(x)<=1024 and
              not any(ord(c)<32 for c in x) for x in v) for k,v in model["parameters"].items()),"exact parameter candidates required")
        check(isinstance(model["save_paths"],list) and all(isinstance(p,str) for p in model["save_paths"]),
              "exact approved save paths required")
    return policy

def authorize_scope(policy,scope,now_ns):
    """Also called by the resource endpoint immediately before native mutation.
    A broken optional human UI is not a prerequisite; the protected hold is.
    """
    validate_policy(policy)
    check(not policy["human_hold"],"operator hold active")
    check(type(now_ns) is int and now_ns<policy["expires_ns"],"task authorization expired")
    check(isinstance(scope,dict) and set(scope)==SCOPE,"exact fixture scope required")
    for key in ("resource_id","endpoint_id","case_id","provider_sha256","plan_sha256","plan_revision","output_root"):
        check(scope[key]==policy[key],"outside approved task: "+key)
    check(scope["provider"]=="comsol_isolated_mph" and scope["peer"]==policy["a04_peer"],
          "outside enrolled provider/writer")
    check(type(scope["expires_ns"]) is int and now_ns<scope["expires_ns"]<=policy["expires_ns"],
          "scope expiry outside task")
    check(isinstance(scope["operation_id"],str) and 0<len(scope["operation_id"])<=128 and
          isinstance(scope["model_sha256"],str) and HASH.fullmatch(scope["model_sha256"]),
          "exact operation and model state required")
    check(isinstance(scope["model_id"],str) and scope["model_id"] in policy["models"],"unapproved model")
    model=policy["models"][scope["model_id"]]
    action=scope["action"]; args=scope["arguments"]
    check(isinstance(action,str) and action in ACTIONS and isinstance(args,dict) and set(args)==ACTIONS[action],
          "unapproved fixture action")
    if action=="create":
        check(args["name"]==model["create_name"],"unapproved model name")
    elif action=="parameter":
        check(isinstance(args["name"],str) and args["name"] in model["parameters"] and
              args["expression"] in model["parameters"][args["name"]],"outside approved parameter candidates")
    else:
        check(args["path"] in model["save_paths"],"unapproved save path")
        save_target(policy["output_root"],args["path"])
    return True

def review_and_sign(*,policy,scope,review,role,observe_reviewer,private_key,now_ns=time.time_ns):
    """Called inside one protected signer process, never by A04/A00.
    Reviewer content is an authenticated AI decision, not proof that its
    scientific assertions are correct. The endpoint independently reads state.
    """
    policy=_json_clone(policy);scope=_json_clone(scope);review=_json_clone(review)
    now=now_ns()
    authorize_scope(policy,scope,now)
    check(policy["execution_mode"]!="HUMAN_REQUIRED","task requires human review")
    check(role in KINDS and isinstance(private_key,Ed25519PrivateKey),"enrolled signer required")
    peer=observe_reviewer()
    check(isinstance(peer,dict) and set(peer)==PEER and peer["role"]==role and
          peer["sid"]==policy["reviewer_sids"][role] and peer["endpoint_id"]==policy["endpoint_id"] and
          type(peer["pid"]) is int and peer["pid"]>0 and type(peer["birth_ns"]) is int and 0<peer["birth_ns"]<=now
          and all(isinstance(peer[k],str) and peer[k].strip() for k in ("worker_id","session_id")),
          "actual independently enrolled review worker required")
    check(isinstance(review,dict) and set(review)=={"decision","scope_sha256","reason","evidence_sha256"} and
          review["scope_sha256"]==content_digest(scope) and review["decision"] in {"ALLOW","DENY","HOLD"} and
          isinstance(review["reason"],str) and 0<len(review["reason"])<=4096 and
          isinstance(review["evidence_sha256"],list) and 0<len(review["evidence_sha256"])<=64 and
          all(isinstance(x,str) and HASH.fullmatch(x) for x in review["evidence_sha256"]),
          "exact AI review decision and evidence references required")
    record={"review":review,"reviewer_peer":peer,"policy_sha256":content_digest(policy),
            "kind":KINDS[role],"principal":policy["principals"][role],"scope_sha256":content_digest(scope)}
    if review["decision"]!="ALLOW":
        return {"decision":review["decision"],"review_record":record}
    check(observe_reviewer()==peer,"review worker changed before signing")
    now=now_ns()
    authorize_scope(policy,scope,now)
    a={"kind":KINDS[role],"principal":policy["principals"][role],"decision":"ALLOW",
       "scope_sha256":content_digest(scope),"issued_ns":now,
       "expires_ns":min(scope["expires_ns"],now+policy["max_grant_ns"])}
    a["signature"]=base64.b64encode(private_key.sign(canonical({"protocol":"paper2simu-a04-build/1","decision":a}))).decode()
    return {"decision":"ALLOW","approval":a,"review_record":record}

class FixtureTaskGate:
    """Resource-side commissioning gate: missing policy permits no mutation.
    An administrator can install the final actual-provider-bound policy after
    read-only inspection. A material change after first admission requires a
    separately approved recommissioning; the operator hold is live.
    """
    def __init__(self,*,resource_id,endpoint_id,root,host_sid,load_policy,load_trust):
        self.resource_id=resource_id;self.endpoint_id=endpoint_id
        self.root=root;self.host_sid=host_sid
        self.load_policy=load_policy;self.load_trust=load_trust;self.pinned=None
    def authorize(self,scope,now):
        try:
            current=validate_policy(_json_clone(self.load_policy()))
            trust=_json_clone(self.load_trust())
        except (OSError,ValueError,TypeError,KeyError) as exc:
            raise PermissionError("actual protected task policy/trust not commissioned") from exc
        check(current["execution_mode"] in {"UNATTENDED","SUPERVISED"},"automatic fixture mode required")
        check(current["resource_id"]==self.resource_id and current["endpoint_id"]==self.endpoint_id and
              current["output_root"]==self.root,"task policy resource mismatch")
        check(self.host_sid not in set(current["service_sids"].values())|set(current["reviewer_sids"].values())|
              {current["a04_peer"]["sid"]},"native host cannot be reviewer, signer or A04 worker")
        check(isinstance(trust,dict) and set(trust)=={"resource_id","endpoint_id","reviewers"} and
              trust["resource_id"]==self.resource_id and trust["endpoint_id"]==self.endpoint_id and
              isinstance(trust["reviewers"],dict) and set(trust["reviewers"])==set(current["principals"].values()),
              "autonomous trust roster mismatch")
        for role,principal in current["principals"].items():
            entry=trust["reviewers"][principal]
            check(isinstance(entry,dict) and set(entry)=={"kind","public_key"} and entry["kind"]==KINDS[role],
                  "autonomous trust duty mismatch")
        material=content_digest({"policy":{k:v for k,v in current.items() if k!="human_hold"},"trust":trust})
        check(self.pinned is None or self.pinned==material,"material task/trust changed; approved recommissioning required")
        authorize_scope(current,scope,now)
        # Pin only an otherwise permitted task; actual dual signatures and
        # native state remain checked by BuildEndpoint on each invocation.
        if self.pinned is None:self.pinned=material
        return True
