"""Schema-driven App Server requests; no release whitelist or silent fallback.

Only explicitly approved permission semantics are implemented. A schema proves
syntax, NOT enforcement. External isolation evidence is mandatory for live
enrollment, including for the older restricted access form.
"""
import copy
import json
from jsonschema import validators
from referencing import Registry

class ProtocolBlocked(ValueError):
    pass

def _local_refs(value):
    if isinstance(value,dict):
        for key,val in value.items():
            if key in {"$ref","$dynamicRef","$recursiveRef"} and (not isinstance(val,str) or not val.startswith("#/")):
                raise ProtocolBlocked("external schema references are not supported")
            _local_refs(val)
    elif isinstance(value,list):
        for val in value:
            _local_refs(val)

class AppProtocol:
    MODES={"RESTRICTED_ACCESS","EXTERNAL_RESTRICTED_READS"}
    def __init__(self,schema,mode):
        if mode not in self.MODES or not isinstance(schema,dict):
            raise ProtocolBlocked("explicit approved policy mode required")
        self.schema=copy.deepcopy(schema)
        self.mode=mode
        _local_refs(self.schema)
        self.bucket="$defs" if "$defs" in self.schema else "definitions"
        self.defs=self.schema.get(self.bucket,{})
        if not isinstance(self.defs,dict):
            raise ProtocolBlocked("generated aggregate schema required")
        for name in ("ThreadStartParams","TurnStartParams","ThreadReadParams"):
            if name not in self.defs:
                raise ProtocolBlocked("missing generated "+name)
    def _deref(self,node):
        visited=set()
        while isinstance(node,dict) and "$ref" in node:
            ref=node["$ref"]
            if ref in visited:
                raise ProtocolBlocked("cyclic parameter definition")
            visited.add(ref)
            node=self.schema
            for part in ref[2:].split("/"):
                try:
                    node=node[part.replace("~1","/").replace("~0","~")]
                except (KeyError,TypeError):
                    raise ProtocolBlocked("unresolved generated schema reference") from None
        return node
    def _declares(self,node,keys):
        node=self._deref(node)
        if not isinstance(node,dict):
            return False
        props=node.get("properties",{})
        if all(k in props for k in keys):
            return True
        return any(self._declares(v,keys) for comb in ("oneOf","anyOf","allOf") for v in node.get(comb,[]))
    def _validate(self,name,params):
        if name not in self.defs:
            raise ProtocolBlocked("missing generated "+name)
        if not self._declares(self.defs[name],params):
            raise ProtocolBlocked("request fields not declared: "+name)
        root=copy.deepcopy(self.schema)
        # Only the aggregate definitions and dialect are needed; do not apply
        # unrelated root union constraints to a parameter object.
        root={k:root[k] for k in ("$schema","definitions","$defs") if k in root}
        root["$ref"]="#/"+self.bucket+"/"+name
        validator=validators.validator_for(root)(root,registry=Registry())
        if not validator.is_valid(params):
            raise ProtocolBlocked("request fails generated schema: "+name)
        return params
    def thread_start(self,cwd):
        return self._validate("ThreadStartParams",{"cwd":str(cwd),"approvalPolicy":"never","sandbox":"read-only","ephemeral":False})
    def turn_start(self,thread,prompt,cwd):
        policy={"type":"readOnly","networkAccess":False}
        if self.mode=="RESTRICTED_ACCESS":
            policy["access"]={"type":"restricted","includePlatformDefaults":True,"readableRoots":[str(cwd)]}
        node=self._deref(self.defs["TurnStartParams"])
        sandbox=node.get("properties",{}).get("sandboxPolicy",{})
        if not self._declares(sandbox,policy):
            raise ProtocolBlocked("approved sandbox fields absent in actual schema")
        return self._validate("TurnStartParams",{"threadId":thread,"input":[{"type":"text","text":prompt}],
                "approvalPolicy":"never","sandboxPolicy":policy})
    def read(self,thread):
        return self._validate("ThreadReadParams",{"threadId":thread,"includeTurns":True})
    def turns(self,thread):
        return self._validate("ThreadTurnsListParams",{"threadId":thread,"limit":2,"itemsView":"full"})
