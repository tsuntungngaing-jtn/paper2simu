"""Host-side UA native review consumer. No enrollment, solver or self-issued grant."""
import base64
import hashlib
import json
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pathlib import Path
from .pc10_host_primitives import protected
from .autonomous_a04_review import NATIVE_SCHEMA, NATIVE_PROTOCOL, NATIVE_RECORD_PROTOCOL, KINDS, authorize_scope
from .historical_evidence import canonical
from .a04_signed_build import verify_approvals, check, _json_clone, HASH
from .review_authority import ReviewAuthority, content_digest, require_verified


def verify_native_reviews(authority, scope, load_bundle, now_ns):
    """Read current host-owned decisions and verify exact operation signatures.

    The trusted host must authenticate protected policy, current hold/veto,
    independent AI worker enrollment and each actual retained audit receipt.
    The loader is a host dependency, never a tool argument or caller JSON.
    """
    check(isinstance(authority, ReviewAuthority) and callable(load_bundle),
          "trusted UA review host required")
    check(callable(now_ns), "live host clock required")
    scope = _json_clone(scope)
    authorize_at = now_ns()
    check(type(authorize_at) is int and authorize_at < scope["expires_ns"],
          "native review scope expired before dispatch")
    bundle = _json_clone(load_bundle(scope))
    # Real independent reviewers sign after dispatch starts. Never verify
    # those decisions against the pre-dispatch clock observation.
    now = now_ns()
    check(type(now) is int and now >= authorize_at, "host review clock moved backwards")
    check(isinstance(bundle,dict) and set(bundle)=={"policy","trust","approvals","receipts"},
          "exact current protected native review bundle required")
    policy, trust, approvals = bundle["policy"], bundle["trust"], bundle["approvals"]
    check(isinstance(policy,dict) and policy.get("schema")==NATIVE_SCHEMA and
          policy.get("execution_mode") in {"UNATTENDED","SUPERVISED"},
          "strict native review policy required")
    authorize_scope(policy,scope,now)
    require_verified(authority,"ua_native_review_context",{"scope":scope,"policy":policy,"trust":trust})
    check(isinstance(trust,dict) and isinstance(trust.get("reviewers"),dict) and
          set(trust["reviewers"]) == set(policy["principals"].values()),
          "exact enrolled native reviewer roster required")
    signatures = verify_approvals(scope,approvals,trust,now,protocol=NATIVE_PROTOCOL)
    receipts = bundle["receipts"]
    check(isinstance(receipts,dict) and set(receipts)==set(KINDS),
          "two actual independent review audit receipts required")
    for role,kind in KINDS.items():
        principal=policy["principals"][role]
        approval=next((a for a in approvals if a["kind"]==kind),None)
        check(approval is not None and approval["principal"]==principal,
              "independent reviewer duty mismatch")
        receipt=receipts[role]
        check(isinstance(receipt,dict) and set(receipt)=={"receipt_path","receipt_sha256"} and
              isinstance(receipt["receipt_path"],str) and receipt["receipt_path"].strip() and
              isinstance(receipt["receipt_sha256"],str) and HASH.fullmatch(receipt["receipt_sha256"]),
              "actual retained signer audit locator required")
        # Verification must check protected readback, matching signed decision,
        # authenticated reviewer/process, evidence and current independent veto.
        require_verified(authority,"ua_native_independent_review_record",
                         {"scope":scope,"policy":policy,"role":role,"approval":approval,"receipt":receipt})
    check(len({r["receipt_sha256"] for r in receipts.values()})==2,
          "distinct independent audit receipts required")
    # Receipt verification and live policy/veto lookup can also take time.
    # Check the context again and revalidate the same signatures, no new dispatch.
    require_verified(authority,"ua_native_review_context",{"scope":scope,"policy":policy,"trust":trust})
    verified_at = now_ns()
    check(type(verified_at) is int and verified_at >= now, "host review clock moved backwards")
    authorize_scope(policy,scope,verified_at)
    verify_approvals(scope,approvals,trust,verified_at,protocol=NATIVE_PROTOCOL)
    return {"scope_sha256":content_digest(scope),"signatures":signatures,
            "receipts":receipts,"verified_at_ns":verified_at}


def read_signed_native_review(payload, audit_root, now, *, protect=protected,
                              trust=None, require_record_signature=False):
    """Read the actual independently protected signer audit, not caller labels.

    The root is supplied by trusted host enrollment. ACL checking is separate
    from content/hash verification; tests can inject only a controlled observer.
    This checks the recorded decision, not whether the AI reasoning is correct
    or whether a later veto exists. The underlying authority still verifies
    independent AI provenance and current decision applicability.
    """
    policy, scope, role = payload["policy"], payload["scope"], payload["role"]
    approval, receipt = payload["approval"], payload["receipt"]
    authorize_scope(policy, scope, now)
    check(role in KINDS, "independent review role required")
    service_sid=policy["service_sids"][role]
    root=protect(audit_root,service_sid)
    check(root.is_dir() and not root.is_relative_to(Path(scope["output_root"])),
          "signer audit root must be outside writable native outputs")
    path=protect(receipt["receipt_path"],service_sid)
    check(path.is_file() and path.parent==root,"receipt outside enrolled signer audit root")
    raw=path.read_bytes()
    check(hashlib.sha256(raw).hexdigest()==receipt["receipt_sha256"],"signer audit receipt changed")
    audit=json.loads(raw)
    check(isinstance(audit,dict) and set(audit)=={"at_ns","service_identity","request","response"},
          "exact signer audit envelope required")
    service=audit["service_identity"]
    check(isinstance(service,dict) and set(service)=={"sid","pid","birth_ns"} and
          service["sid"]==service_sid and type(service["pid"]) is int and service["pid"]>0 and
          type(service["birth_ns"]) is int and type(audit["at_ns"]) is int and
          0<service["birth_ns"]<=approval["issued_ns"]<=audit["at_ns"]<=now,
          "signer audit service identity or chronology differs")
    request,response=audit["request"],audit["response"]
    fields={"decision","approval","review_record"}
    check(isinstance(request,dict) and set(request)=={"scope","review"} and request["scope"]==scope and
          isinstance(response,dict) and fields<=set(response)<=fields|{"review_record_signature"} and
          response["decision"]=="ALLOW" and response["approval"]==approval,
          "signer audit does not contain exact ALLOW and approval")
    record=response["review_record"]
    check(isinstance(record,dict) and set(record)=={"review","reviewer_peer","policy_sha256","kind",
          "principal","scope_sha256"} and record["review"]==request["review"] and
          record["policy_sha256"]==content_digest(policy) and record["scope_sha256"]==content_digest(scope) and
          record["kind"]==KINDS[role] and record["principal"]==policy["principals"][role],
          "signer audit scope or policy differs")
    peer=record["reviewer_peer"]
    check(isinstance(peer,dict) and set(peer)=={"role","worker_id","session_id","endpoint_id","sid","pid","birth_ns"} and
          peer["role"]==role and peer["sid"]==policy["reviewer_sids"][role] and
          peer["endpoint_id"]==scope["endpoint_id"] and type(peer["pid"]) is int and peer["pid"]>0 and
          type(peer["birth_ns"]) is int and 0<peer["birth_ns"]<=approval["issued_ns"] and
          all(isinstance(peer[k],str) and peer[k].strip() for k in ("worker_id","session_id")),
          "actual recorded independent reviewer identity differs")
    review=record["review"]
    check(isinstance(review,dict) and set(review)=={"decision","scope_sha256","reason","evidence_sha256"} and
          review["decision"]=="ALLOW" and review["scope_sha256"]==content_digest(scope) and
          isinstance(review["reason"],str) and bool(review["reason"].strip()) and
          isinstance(review["evidence_sha256"],list) and bool(review["evidence_sha256"]) and
          all(isinstance(x,str) and HASH.fullmatch(x) for x in review["evidence_sha256"]),
          "actual recorded review evidence required")
    signature=response.get("review_record_signature")
    check(not require_record_signature or (trust is not None and isinstance(signature,str)),
          "actual independent signed review record required")
    if trust is not None and "review_record_signature" in response:
        try:
            entry=trust["reviewers"][approval["principal"]]
            check(trust["resource_id"]==scope["resource_id"] and trust["endpoint_id"]==scope["endpoint_id"]
                  and entry["kind"]==KINDS[role],"review record trust scope differs")
            key=Ed25519PublicKey.from_public_bytes(base64.b64decode(entry["public_key"],validate=True))
            key.verify(base64.b64decode(signature,validate=True),
                       canonical(dict(protocol=NATIVE_RECORD_PROTOCOL,approval=approval,review_record=record)))
        except (KeyError,ValueError,TypeError,InvalidSignature) as exc:
            raise PermissionError("independent review record signature invalid") from exc
    return audit


class ProtectedNativeReviewHost:
    """Compose the existing trusted authority with protected signer receipts.

    The administrator/host supplies existing protected config and role-specific
    audit roots. dispatch_reviews is an enrolled AI dispatch adapter, not a
    model-controlled function or automatic signer. No authority is synthesized.
    The host's original verifier must approve real AI provenance and current
    veto status; a valid signature/audit alone never substitutes for that.
    """
    def __init__(self, *, base_authority, administrator_sid, policy_path, trust_path,
                 audit_roots, dispatch_reviews, now_ns, protect=protected,require_record_signature=False):
        check(isinstance(base_authority,ReviewAuthority) and callable(dispatch_reviews) and
              callable(now_ns) and isinstance(administrator_sid,str) and administrator_sid.strip() and
              isinstance(audit_roots,dict) and set(audit_roots)==set(KINDS),
              "trusted enrolled native review host configuration required")
        self.base=base_authority
        self.sid=administrator_sid
        self.policy_path=Path(policy_path)
        self.trust_path=Path(trust_path)
        self.audit_roots={k:Path(v) for k,v in audit_roots.items()}
        self.dispatch_reviews=dispatch_reviews
        self.now_ns=now_ns
        self.protect=protect
        self.require_record_signature=require_record_signature
        self.authority=ReviewAuthority(self.base.plan_sha256,self.base.index_sha256,self.verify)

    def _context(self):
        values=[]
        for path in (self.policy_path,self.trust_path):
            self.protect(path.parent,self.sid)
            path=self.protect(path,self.sid)
            values.append(json.loads(path.read_bytes()))
        return values

    def load_bundle(self, scope):
        policy,trust=self._context()
        check(policy.get("schema")==NATIVE_SCHEMA,"actual native review policy required")
        authorize_scope(policy,scope,self.now_ns())
        require_verified(self.base,"ua_native_review_context",
                         {"scope":scope,"policy":policy,"trust":trust})
        results=self.dispatch_reviews(_json_clone(scope))
        check(isinstance(results,dict) and set(results)==set(KINDS),
              "both independently dispatched review responses required")
        approvals,receipts=[],{}
        for role in KINDS:
            result=results[role]
            check(isinstance(result,dict) and result.get("decision")=="ALLOW" and
                  all(k in result for k in ("approval","receipt_path","receipt_sha256")),
                  "independent reviewer denied, held or failed")
            approvals.append(result["approval"])
            receipts[role]={k:result[k] for k in ("receipt_path","receipt_sha256")}
        return {"policy":policy,"trust":trust,"approvals":approvals,"receipts":receipts}

    def verify(self, kind, payload):
        if kind not in {"ua_native_review_context","ua_native_independent_review_record"}:
            return self.base.verify(kind,payload)
        policy,trust=self._context()
        if policy!=payload["policy"]:
            return False
        if kind=="ua_native_review_context":
            return trust==payload["trust"] and self.base.verify(kind,payload) is True
        role=payload["role"]
        audit=read_signed_native_review(payload,self.audit_roots[role],self.now_ns(),protect=self.protect,
                                        trust=trust,require_record_signature=self.require_record_signature)
        # The host's original independent verifier must authenticate AI
        # provenance and any later veto; protected content is not that proof.
        return self.base.verify(kind,dict(payload,audit=audit)) is True


def _role_gateways(gateway):
    from .host_gateway import HostGateway
    if isinstance(gateway,HostGateway):
        return {role:gateway for role in KINDS}
    check(isinstance(gateway,dict) and set(gateway)==set(KINDS)
          and all(isinstance(x,HostGateway) for x in gateway.values()),
          "enrolled role gateways required")
    return dict(gateway)


def _gateway_decisions(independent, gateways, bindings, scope, *, dispatch=False):
    from .historical_evidence import canonical
    check(isinstance(bindings,dict) and set(bindings)==set(KINDS),
          "two approved original AI review dispatches required")
    require_verified(independent,"ua_native_gateway_dispatch_bindings",
                     {"scope":scope,"bindings":bindings})
    receipts,decisions={},{}
    exact_scope=canonical(scope).decode("utf-8")
    for role,binding in bindings.items():
        gateway=gateways[role]
        check(isinstance(binding,dict) and binding.get("role")==role
              and binding.get("scope")=="independent_review"
              and binding.get("plan_sha256")==scope["plan_sha256"]
              and binding.get("operation_id")==scope["operation_id"],
              "gateway dispatch does not bind original independent operation")
        if dispatch:
            prompt=gateway.approved_prompt(binding)
            check(exact_scope in prompt and "a04_submit_independent_review" in prompt,
                  "approved reviewer prompt must bind scope and actual role signer tool")
    # Validate both immutable bindings before either independent provider is
    # dispatched. Separate role transports can work concurrently; waiting for
    # A05 before starting A07 consumes A05's signed approval lifetime.
    # Shared legacy transports retain serial access. Never retry an uncertain
    # dispatch here: the original Gateway owns all call identities and recovery.
    if dispatch and len({gateways[role].enrollment["provider_instance"] for role in bindings})==len(bindings):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(bindings)) as pool:
            pending={role:pool.submit(gateways[role].dispatch_or_lookup,binding)
                     for role,binding in bindings.items()}
            raw_results={role:future.result() for role,future in pending.items()}
    else:
        raw_results={role:(gateways[role].dispatch_or_lookup(binding) if dispatch
                           else gateways[role].lookup_original(binding))
                     for role,binding in bindings.items()}
    # Both results must pass the original receipt, scope and identity checks.
    # No native grant or signature is synthesized by the concurrent dispatcher.
    for role,binding in bindings.items():
        gateway=gateways[role]
        receipt=json.loads(raw_results[role])
        check(gateway.verify_receipt(receipt)
              and receipt.get("host_binding")==binding
              and receipt.get("identity_kind")=="app_server_thread_worker"
              and receipt.get("provider_observation",{}).get("status")=="completed",
              "actual completed independent gateway receipt required")
        require_verified(independent,"round12_worker_receipt",receipt)
        check(gateway.prompt_contains(binding,exact_scope),
              "actual reviewer prompt lacks exact native scope")
        outputs=receipt["provider_observation"].get("outputs")
        check(isinstance(outputs,list) and len(outputs)==1
              and isinstance(outputs[0],dict) and isinstance(outputs[0].get("text"),str),
              "one structured AI review output required")
        decision=json.loads(outputs[0]["text"])
        check(isinstance(decision,dict) and set(decision)=={
              "decision","scope_sha256","reason","evidence_sha256"}
              and decision["scope_sha256"]==content_digest(scope)
              and decision["decision"]=="ALLOW",
              "actual AI review did not allow this exact operation")
        receipts[role]=receipt
        decisions[role]=decision
    ids=[v["actual_identity"] for v in receipts.values()]
    check(all(isinstance(v,dict) and all(isinstance(v.get(k),str) and v[k]
              for k in ("provider_id","provider_instance","worker_id","thread_id","call_id"))
              for v in ids),"actual provider worker identities required")
    check(len({(v["provider_instance"],v["thread_id"]) for v in ids})==2
          and len({(v["provider_instance"],v["worker_id"]) for v in ids})==2
          and len({(v["provider_instance"],v["call_id"]) for v in ids})==2,
          "independent AI worker identities required")
    return receipts,decisions,ids


class GatewaySignerDispatch:
    """Dispatch approved AI review turns; consume their own signer audit.

    Each role's isolated provider must already be enrolled with its own
    signer MCP proxy. A04 never calls the signing pipe, holds reviewer keys,
    or forwards a decision under a different OS principal. Missing audit,
    expired signature may trigger the next separately pre-approved original
    review round; missing audit, veto or unresolved turn blocks. No synthetic
    renewal, no replacement native operation, no automatic grant issuance.
    """
    def __init__(self,*,authority,gateways,bindings_for_scope,policy_path,
                 administrator_sid,audit_roots,now_ns,protect=protected):
        self.authority=authority
        self.gateways=_role_gateways(gateways)
        check(isinstance(authority,ReviewAuthority) and callable(bindings_for_scope)
              and callable(now_ns) and set(audit_roots)==set(KINDS),
              "approved role dispatch and protected audit configuration required")
        check(len({g.enrollment["provider_instance"] for g in self.gateways.values()})==2,
              "distinct enrolled provider instances required for signer dispatch")
        self.bindings=bindings_for_scope
        self.policy_path=Path(policy_path)
        self.sid=administrator_sid
        self.roots=dict(audit_roots)
        self.now_ns=now_ns
        self.protect=protect
        self._active=None

    def active_bindings(self,scope):
        check(self._active is not None and self._active[0]==content_digest(scope),
              "no current selected actual review round")
        return _json_clone(self._active[1])

    def __call__(self,scope):
        self._active=None
        policy=json.loads(self.protect(self.policy_path,self.sid).read_bytes())
        authorize_scope(policy,scope,self.now_ns())
        rounds=_json_clone(self.bindings(scope))
        if isinstance(rounds,dict):
            rounds=[rounds]
        check(isinstance(rounds,list) and 0<len(rounds)<=32 and
              all(isinstance(b,dict) and set(b)==set(KINDS) for b in rounds),
              "finite preapproved independent review rounds required")
        for role in KINDS:
            ids=[b[role]["idempotency_key"] for b in rounds]
            check(len(set(ids))==len(ids),"review renewal cannot replay an original dispatch")
        if len(rounds)>1:
            require_verified(self.authority,"ua_native_review_rounds",
                             {"scope":scope,"rounds":rounds,"policy":policy})
        for bindings in rounds:
            authorize_scope(policy,scope,self.now_ns())
            results=self._round(scope,policy,bindings)
            if all(v["approval"]["expires_ns"]>self.now_ns() for v in results.values()):
                self._active=(content_digest(scope),bindings)
                return results
        raise PermissionError("actual independent signature expired; approved review rounds exhausted")

    def _round(self,scope,policy,bindings):
        require_verified(self.authority,"ua_native_role_signer_enrollment",
                         {"scope":scope,"policy":policy,"bindings":bindings,
                          "enrollments":{k:g.enrollment for k,g in self.gateways.items()}})
        receipts,decisions,_ids=_gateway_decisions(self.authority,self.gateways,
                                                   bindings,scope,dispatch=True)
        results={}
        for role in KINDS:
            root=self.protect(self.roots[role],policy["service_sids"][role])
            check(root.is_dir() and not root.is_relative_to(Path(scope["output_root"])),
                  "private role signer audit root required")
            matches=[]
            for path in root.glob("*.json"):
                path=self.protect(path,policy["service_sids"][role])
                raw=path.read_bytes()
                audit=json.loads(raw)
                request=audit.get("request")
                if not isinstance(request,dict) or request.get("scope")!=scope:
                    continue
                response=audit.get("response",{})
                # Any retained non-ALLOW for this scope is conservative hold.
                check(response.get("decision")=="ALLOW","retained signer veto or unresolved review")
                if audit["request"].get("review")!=decisions[role]:
                    continue
                ref={"receipt_path":str(path),"receipt_sha256":hashlib.sha256(raw).hexdigest()}
                payload=dict(scope=scope,policy=policy,role=role,
                             approval=response["approval"],receipt=ref)
                read_signed_native_review(payload,root,self.now_ns(),protect=self.protect)
                # Signer must correspond to this original round, not a
                # retained identical decision from an earlier AI turn.
                attempted=receipts[role]["lifecycle"]["start_intent"]["attempted_at"]
                check(type(attempted) in (int,float),"actual provider start intent required")
                if response["approval"]["issued_ns"]>=int(attempted*1_000_000_000):
                    matches.append((response["approval"]["issued_ns"],dict(response,**ref)))
            check(bool(matches),"actual current signer audit absent; no automatic re-sign")
            matches.sort(key=lambda x:x[0])
            check(len(matches)==1 or matches[-2][0]!=matches[-1][0],
                  "ambiguous current signer audit")
            result=matches[-1][1]
            require_verified(self.authority,"ua_native_role_signer_binding",
                             {"scope":scope,"role":role,"receipt":receipts[role],"signer":result})
            results[role]=result
        return results


def gateway_native_review_authority(independent, gateway, bindings_for_scope):
    """Bind existing read-only AI dispatch receipts to native signer audits.

    Use the actual enrolled gateway's durable original receipts. The protected
    host provides the approved scope-to-dispatch mapping and the independent
    authority still decides provenance, eligibility and live veto. No signer
    keys, provider login, new dispatch IDs, or native execution here.
    """
    gateways=_role_gateways(gateway)
    check(isinstance(independent,ReviewAuthority) and callable(bindings_for_scope),
          "enrolled gateway and approved review bindings required")

    def verify(kind,payload):
        if kind!="ua_native_independent_review_record":
            return independent.verify(kind,payload) is True
        scope=payload["scope"]
        role=payload["role"]
        check(role in KINDS and scope["plan_sha256"]==independent.plan_sha256,
              "native review outside original plan")
        bindings=_json_clone(bindings_for_scope(scope))
        receipts,decisions,ids=_gateway_decisions(independent,gateways,bindings,scope)
        audit=payload["audit"]
        check(audit["request"]["scope"]==scope
              and audit["request"]["review"]==decisions[role]
              and audit["response"]["review_record"]["review"]==decisions[role],
              "signed review differs from actual AI output")
        # The independent authority, not the gateway MAC, must authenticate the
        # relationship between the actual AI worker and enrolled signer peer,
        # the evidence itself and any later independent veto.
        return independent.verify(kind,dict(payload,
                    provider_receipt=receipts[role],
                    independent_provider_identities=ids)) is True

    return ReviewAuthority(independent.plan_sha256,independent.index_sha256,verify)
