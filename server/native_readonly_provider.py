"""Host-mediated COMSOL/official PyFluent MCP read-only capability bridge.

Use an already connected, independently enrolled MCP ClientSession. No launch,
connect, mutation, arbitrary code, stop, or solve is exposed. A live method
must have actual retained VACA evidence, not merely a tool name.
"""
from jsonschema import validators
from referencing import Registry
from .app_protocol import _local_refs
from .review_authority import content_digest,require_verified
from .method_evidence import verify_method

READ_TOOLS={"comsol":{"comsol_doctor","comsol_status","inspect_current_model","get_model_tree"},
            "fluent":{"session_status","solver_status","get_state","find_api","get_help",
                      "summarize_setup","mesh_quality","list_fields"}}

async def inspect_method(session,*,binding,method,arguments,manifest,approval,root,approved_digest,
                         authority,observe_session,request_id):
    """Single read-only call, independently verified provider identity before/after."""
    if method not in READ_TOOLS.get(binding.get("solver_family"),set()):
        raise PermissionError("only explicit read-only provider methods supported")
    if not callable(observe_session) or not isinstance(request_id,str) or not request_id:
        raise ValueError("trusted session observer and request identity required")
    if not isinstance(arguments,dict):
        raise ValueError("typed tool arguments required")
    policy=verify_method(binding,method,manifest,approval,root=root,approved_digest=approved_digest)
    if policy["status"]!="PASS":
        return dict(policy,execution_performed=False)
    before=await observe_session(session)
    if before.get("binding")!=binding or before.get("isolated") is not True or before.get("read_only_acl") is not True:
        raise PermissionError("live isolated session binding/ACL absent")
    require_verified(authority,"round13_native_readonly_session",before)
    listing=await session.list_tools()
    if getattr(listing,"nextCursor",None):
        raise ValueError("complete tool inventory required")
    tools=[t for t in listing.tools if t.name==method]
    if len(tools)!=1:
        raise ValueError("exact unambiguous actual tool required")
    schema=tools[0].inputSchema
    _local_refs(schema)
    validator=validators.validator_for(schema)(schema,registry=Registry())
    validator.validate(arguments)
    request={"binding":binding,"method":method,"arguments_sha256":content_digest(arguments),
             "schema_sha256":content_digest(schema),"request_id":request_id,
             "before_sha256":content_digest(before)}
    require_verified(authority,"round13_native_method_request",request)
    result=await session.call_tool(method,arguments=arguments)
    after=await observe_session(session)
    if after.get("binding")!=binding or after.get("isolated") is not True or after.get("read_only_acl") is not True:
        raise ValueError("provider session changed during call")
    require_verified(authority,"round13_native_readonly_session",after)
    raw=result.model_dump(mode="json",exclude_none=True)
    receipt={"request":request,"after_sha256":content_digest(after),"result":raw,"result_sha256":content_digest(raw)}
    require_verified(authority,"round13_native_readback",receipt)
    return {"status":"FAIL" if result.isError else "READ_ONLY_OBSERVED","receipt":receipt,
            "execution_performed":True,"scientific_status":"NOT_RUN","native_execution_authorized":False}
