"""Narrow MPh fixture provider in a dedicated standalone host process."""
import hashlib
import os
import tempfile
import shutil
from pathlib import Path
from .a04_signed_build import check, _canonical_directory, save_target
from .review_authority import content_digest

def file_sha(path):
    with Path(path).open("rb") as f:
        h=hashlib.sha256()
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

class IsolatedMphBuild:
    def __init__(self,client,*,root,resource_id,endpoint_id,host_fingerprint):
        check(client.standalone is True and not client.models(),"new empty standalone MPh session required")
        self.client=client;self.root=_canonical_directory(root);self.resource_id=resource_id
        self.endpoint_id=endpoint_id;self.host_fingerprint=host_fingerprint;self.models={}
        self.client.caching(False)
    def fingerprint(self):
        check(self.client.standalone is True,"standalone session lost")
        return content_digest({"provider":"comsol_isolated_mph","resource_id":self.resource_id,
              "endpoint_id":self.endpoint_id,"version":self.client.version,"vendor_version":str(self.client.java.getComsolVersion()),"host":self.host_fingerprint})
    def _state(self,model_id):
        model=self.models.get(model_id)
        if model is None: return {"model_id":model_id,"state":"ABSENT"}
        return {"model_id":model_id,"tag":str(model.java.tag()),"parameters":dict(model.parameters())}
    def state_digest(self,model_id):
        # Scope limited to known empty models and parameter-only operations.
        return content_digest({"provider_sha256":self.fingerprint(),"state":self._state(model_id)})
    def preflight(self,model_id,action,args):
        check(set(str(m.java.tag()) for m in self.client.models())==set(str(m.java.tag()) for m in self.models.values()),"foreign or missing model in isolated provider")
        if action=="create":
            check(model_id not in self.models and args["name"] not in self.client.names(),"model already exists")
        else:
            check(model_id in self.models,"unknown fixture model")
    def apply(self,model_id,action,args):
        self.preflight(model_id,action,args)
        if action=="create":
            check(model_id not in self.models and args["name"] not in self.client.names(),"model already exists")
            model=self.client.create(args["name"])
            self.models[model_id]=model
            check(str(model.java.tag()) in {str(m.java.tag()) for m in self.client.models()},"created model not observed")
        elif action=="parameter":
            model=self.models[model_id]
            model.parameter(args["name"],args["expression"])
            check(model.parameter(args["name"])==args["expression"],"parameter expression readback mismatch")
        elif action=="save":
            model=self.models[model_id]
            target=save_target(self.root,args["path"])
            expected=dict(model.parameters())
            # Provider-owned directory under admin-approved protected root.
            # Publication never overwrites a prior file.
            temp=Path(tempfile.mkdtemp(prefix="a04-stage-",dir=target.parent))
            try:
                stage=temp/"fixture.mph"
                model.save(stage)
                check(stage.is_file() and stage.stat().st_size>0 and stage.stat().st_nlink==1,"native save missing")
                before=file_sha(stage)
                self.client.caching(False)
                reopened=self.client.load(stage)
                check(str(reopened.java.tag())!=str(model.java.tag()),"native reopen returned original in-memory model")
                try:
                    check(dict(reopened.parameters())==expected,"reopened parameter expressions differ")
                finally:
                    self.client.remove(reopened)
                check(file_sha(stage)==before,"reopen altered saved bytes")
                target=save_target(self.root,args["path"])
                if os.name=="nt":
                    os.rename(stage,target) # Windows raises if target exists.
                else:
                    os.link(stage,target)  # exclusive publication for fixture tests.
                    stage.unlink()
                check(file_sha(target)==before,"published MPH differs")
            except BaseException:
                # Preserve any staged bytes for original-operation reconciliation.
                raise
            else:
                shutil.rmtree(temp)
            return {"model_id":model_id,"parameters":expected,"mph_path":str(target),
                    "mph_sha256":before,"reopen_verified":True,"model_sha256":self.state_digest(model_id)}
        else:
            raise PermissionError("unsupported provider action")
        return {"state":self._state(model_id),"model_sha256":self.state_digest(model_id)}
