"""Host-side UA native review consumer. No enrollment, solver or self-issued grant."""
from .autonomous_a04_review import NATIVE_SCHEMA, NATIVE_PROTOCOL, KINDS, authorize_scope
from .a04_signed_build import verify_approvals, check, _json_clone, HASH
from .review_authority import ReviewAuthority, content_digest, require_verified


def verify_native_reviews(authority, scope, load_bundle, now):
    """Read current host-owned decisions and verify exact operation signatures.

    The trusted host must authenticate protected policy, current hold/veto,
    independent AI worker enrollment and each actual retained audit receipt.
    The loader is a host dependency, never a tool argument or caller JSON.
    """
    check(isinstance(authority, ReviewAuthority) and callable(load_bundle),
          "trusted UA review host required")
    scope = _json_clone(scope)
    bundle = _json_clone(load_bundle(scope))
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
    return {"scope_sha256":content_digest(scope),"signatures":signatures}
