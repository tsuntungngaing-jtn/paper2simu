"""Fixed, local-only role-side App Server entry for already enrolled Windows accounts.

The OS/site administrator provisions each separate account and fixed launch
action. A04 neither receives nor uses reviewer credentials. The role-side
process starts the pinned App Server itself and exposes only the existing
read-only lifecycle interface, not a generic RPC, shell, or native tool relay.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import threading
import time
from types import SimpleNamespace

from .a04_pipe_host import _pipe,_security,receive,send,call_pipe
from .a04_windows_peer import local_process_identity,observe_connected_peer
from .app_protocol import AppProtocol
from .codex_app_server import AppServer
from .historical_evidence import canonical as encoded
from .native_first import digest
from .pc10_host_primitives import canonical,protected,read_ref,sha_file,source_digest
from .review_authority import content_digest,require_permission as require

SCHEMA="ua-role-host/1"
FIELDS={"schema","administrator_sid","role","role_sid","writer_sid","endpoint_id","pipe",
        "source_sha256","gateway_config","enrollment","roster","registry"}
SCIENTIFIC_CALLER="INDEPENDENT_REVIEW_SERVICE"
PIN_FIELDS={"pipe","server_identity","provider_identity","role_config_sha256"}
ROLE_CONFIG_FIELDS={"executable","profile","workspace","gateway_db","schema_file",
                    "executable_sha256","schema_file_sha256","mode","permission_mode",
                    "production_access","enrollment_sha256"}
METHODS={"info":set(),"start_thread":{"cwd","binding_key","prompt_sha256"},"start_turn":{"thread","prompt"},
         "read_turn":{"thread","turn"},"discover_original_turn":{"thread"},
         "wait_terminal":{"thread","turn"},"start_observation":{"thread","turn"}}


def _identity(value):
    return (isinstance(value,dict) and set(value)=={"sid","pid","birth_ns"}
            and isinstance(value["sid"],str) and bool(value["sid"])
            and type(value["pid"]) is int and value["pid"]>0
            and type(value["birth_ns"]) is int and value["birth_ns"]>0)


def _roster_prompts(roster,enrollment,role):
    require(isinstance(roster,dict) and roster,"actual approved role roster required")
    prompts={}
    for key,task in roster.items():
        require(isinstance(task,dict) and set(task)=={"binding","prompt"}
                and isinstance(task["binding"],dict),"exact approved role task required")
        binding=task["binding"]
        require(binding.get("idempotency_key")==key and binding.get("role")==role
                and binding.get("scope")=="independent_review"
                and binding.get("host_id")==enrollment["host_id"]
                and binding.get("host_enrollment_sha256")==content_digest(enrollment)
                and isinstance(task["prompt"],str) and bool(task["prompt"].strip()),
                "role task outside original enrollment")
        prompts[key]=task["prompt"]
    return prompts


class RoleLifecycle:
    """Role-local lifecycle adapter. The original Gateway remains durable owner.

    A thread created by this process may start only once, with an exact
    approved prompt. Mark before dispatch; ambiguity never permits replay.
    Historical readback is read-only in this dedicated role profile.
    """
    def __init__(self,client,workspace,prompts,info):
        self.client=client
        self.workspace=str(workspace)
        self.prompts=dict(prompts)
        self.info=info
        self.threads={}
        self.used=set()
        self.lock=threading.RLock()

    def dispatch(self,request):
        require(isinstance(request,dict) and set(request)=={"method","params"},
                "exact role lifecycle request required")
        name,args=request["method"],request["params"]
        require(isinstance(name,str) and name in METHODS and isinstance(args,dict)
                and set(args)==METHODS[name] and all(isinstance(v,str) and v for v in args.values()),
                "only approved read-only lifecycle methods allowed")
        with self.lock:
            if name=="info":
                return self.info
            if name=="start_thread":
                key=args["binding_key"]
                prompt=self.prompts.get(key)
                require(args["cwd"]==self.workspace and key not in self.used
                        and prompt is not None and hashlib.sha256(prompt.encode()).hexdigest()==args["prompt_sha256"],
                        "original unused role task/workspace required")
                # Mark before the provider RPC; a lost response is not a new task.
                self.used.add(key)
                thread=self.client.start_thread(self.workspace)
                require(thread not in self.threads,"duplicate provider thread identity")
                self.threads[thread]=(key,False)
                return thread
            if name=="start_turn":
                thread=args["thread"]
                bound=self.threads.get(thread)
                require(bound is not None and bound[1] is False
                        and args["prompt"]==self.prompts[bound[0]],"exact approved unused role thread/prompt required")
                self.threads[thread]=(bound[0],True)
                return self.client.start_turn(thread,args["prompt"])
            if name=="read_turn":
                return self.client.read_turn(args["thread"],args["turn"])
            if name=="discover_original_turn":
                return self.client.discover_original_turn(args["thread"])
            if name=="wait_terminal":
                self.client.wait_terminal(args["thread"],args["turn"])
                return None
            return self.client.start_observation(args["thread"],args["turn"])


class RoleAppServer(AppServer):
    """Authenticated local role transport; use existing Gateway interface.

    No raw RPC exposure, no direct OS launch by the A04 process. Closing
    this consumer is not a cancellation or terminal proof for the provider.
    """
    def __init__(self,*,pin,configuration,enrollment,roster,protocol,exchange=call_pipe,
                 observe=local_process_identity,timeout=90):
        require(isinstance(pin,dict) and set(pin)==PIN_FIELDS and _identity(pin["server_identity"])
                and _identity(pin["provider_identity"]) and digest(pin["role_config_sha256"])
                and pin["server_identity"]["sid"]==pin["provider_identity"]["sid"]
                and pin["server_identity"]["pid"]!=pin["provider_identity"]["pid"]
                and type(timeout) in (int,float) and 1<=timeout<=300,
                "exact independently enrolled role transport required")
        _pipe(pin["pipe"])
        self.pin=json.loads(encoded(pin));self.exchange=exchange
        self.observe=observe;self.timeout=timeout;self.protocol=protocol
        self.broken=False;self.serial=threading.RLock()
        self.process=SimpleNamespace(pid=pin["provider_identity"]["pid"])
        self._configuration=json.loads(encoded(configuration))
        self._enrollment=json.loads(encoded(enrollment))
        self._roster=json.loads(encoded(roster))
        self._roster_sha256=content_digest(self._roster)
        self._check_processes()
        info=self._call("info")
        expected=dict(role=enrollment["roles"][0],role_config_sha256=pin["role_config_sha256"],
            gateway_configuration_sha256=content_digest({k:v for k,v in configuration.items() if k!="role_transport"}),
            enrollment_sha256=content_digest(enrollment),roster_sha256=self._roster_sha256,
            service_identity=pin["server_identity"],provider_identity=pin["provider_identity"])
        require(isinstance(info,dict) and set(info)==set(expected)|{"initialize"}
                and all(info[k]==v for k,v in expected.items()) and isinstance(info["initialize"],dict),
                "actual role service configuration differs")
        self.initialize_observation=info["initialize"]

    def _check_processes(self):
        for key in ("server_identity","provider_identity"):
            expected=self.pin[key]
            require(self.observe(expected["pid"])==expected,"original role process identity differs")

    def _call(self,method,**params):
        with self.serial:
            require(not self.broken,"original role transport uncertain; reconcile, never replay")
            self._check_processes()
            reply=queue.Queue(maxsize=1)
            def exchange():
                try:
                    result=self.exchange(self.pin["pipe"],self.pin["server_identity"],
                                         dict(method=method,params=params))
                    reply.put((True,result))
                except Exception:
                    reply.put((False,None))
            threading.Thread(target=exchange,daemon=True).start()
            try:
                ok,response=reply.get(timeout=self.timeout)
            except queue.Empty:
                self.broken=True
                raise TimeoutError("original role response unknown; reconcile") from None
            if not ok or not isinstance(response,dict) or set(response)!={"ok","result"} or response["ok"] is not True:
                self.broken=True
                raise RuntimeError("original role response denied or unknown; reconcile")
            self._check_processes()
            return response["result"]

    def start_thread(self,cwd):
        raise PermissionError("original Gateway task binding required")
    def start_approved_thread(self,binding,prompt,cwd):
        key=binding["idempotency_key"]
        require(self._roster.get(key)=={"binding":binding,"prompt":prompt},
                "original approved role roster binding required")
        return self._call("start_thread",cwd=str(cwd),binding_key=key,
                          prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    def start_turn(self,thread,prompt): return self._call("start_turn",thread=thread,prompt=prompt)
    def read_turn(self,thread,turn): return self._call("read_turn",thread=thread,turn=turn)
    def discover_original_turn(self,thread): return self._call("discover_original_turn",thread=thread)
    def wait_terminal(self,thread,turn): return self._call("wait_terminal",thread=thread,turn=turn)
    def start_observation(self,thread,turn): return self._call("start_observation",thread=thread,turn=turn)
    def rpc(self,method,params):
        raise PermissionError("raw App Server RPC not exposed through role transport")
    def close(self): self.broken=True

    def observation(self):
        self._check_processes()
        p=self.pin["provider_identity"]
        return dict(pid=p["pid"],process_birth_id=str(p["birth_ns"]),os_identity=p["sid"],
            provider_instance=self._enrollment["provider_instance"],
            configuration_sha256=content_digest(self._configuration),
            service_identity=self.pin["server_identity"],provider_identity=p)


def serve(config_path,config_sha256,administrator_sid):
    """Run only inside the separately provisioned A05 or A07 account.

    No account creation, passwords, token duplication, privilege elevation or
    task registration. Site enrollment and actual isolation probes are external.
    """
    require(os.name=="nt","actual Windows role account required")
    import win32pipe,win32file,pywintypes
    path=protected(config_path,administrator_sid)
    protected(path.parent,administrator_sid)
    require(digest(config_sha256) and sha_file(path)==config_sha256,
            "original pinned role configuration required")
    cfg=json.loads(path.read_bytes())
    require(isinstance(cfg,dict) and (set(cfg)==FIELDS or
                (set(cfg)==FIELDS|{"caller_role"} and cfg["caller_role"]==SCIENTIFIC_CALLER))
            and cfg["schema"]==SCHEMA
            and cfg["administrator_sid"]==administrator_sid and cfg["role"] in {"A05","A07"}
            and len({cfg["role_sid"],cfg["writer_sid"],administrator_sid})==3
            and cfg["source_sha256"]==source_digest(),"original independent role deployment required")
    caller_role=cfg.get("caller_role","A04")
    me=local_process_identity(os.getpid())
    require(me["sid"]==cfg["role_sid"],"actual enrolled independent role SID required")
    g=cfg["gateway_config"];e=cfg["enrollment"]
    require(isinstance(g,dict) and set(g)==ROLE_CONFIG_FIELDS
            and g["mode"]=="ISOLATED_READ_ONLY" and g["production_access"] is False
            and e["roles"]==[cfg["role"]] and e["native_writes"] is False
            and e["provider_acl"]=="READ_ONLY_ENFORCED"
            and g["enrollment_sha256"]==content_digest(e)
            and time.time()<e["expires_at"],"exact isolated role configuration required")
    prompts=_roster_prompts(cfg["roster"],e,cfg["role"])
    executable=canonical(g["executable"]);schema=canonical(g["schema_file"])
    require(sha_file(executable)==g["executable_sha256"] and sha_file(schema)==g["schema_file_sha256"],
            "original approved role executable/schema differs")
    workspace=canonical(g["workspace"]);profile=canonical(g["profile"])
    protocol=AppProtocol(json.loads(schema.read_bytes()),g["permission_mode"])
    protocol.thread_start(workspace);protocol.turn_start("preflight","preflight",workspace)
    # Use only the approved role account's own environment. No A04
    # credentials, process environment, arbitrary commands or shell.
    env={k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","WINDIR","PATH","TEMP","TMP","USERPROFILE","APPDATA",
        "LOCALAPPDATA","HOMEDRIVE","HOMEPATH","PROGRAMFILES","PROGRAMFILES(X86)",
        "PROGRAMDATA","COMSPEC","SYSTEMDRIVE"}}
    env["CODEX_HOME"]=str(profile)
    name=_pipe(cfg["pipe"])
    security=_security(me["sid"],[cfg["writer_sid"]])
    pipe=win32pipe.CreateNamedPipe(name,3|0x00080000,0x8,1,65536,65536,0,security)
    client=None
    try:
        client=AppServer.launch(executable,profile=profile,cwd=workspace,env=env,protocol=protocol)
        actual=local_process_identity(client.process.pid)
        require(actual["sid"]==me["sid"] and actual["pid"]!=me["pid"],"actual independent provider process required")
        info=dict(role=cfg["role"],role_config_sha256=config_sha256,
            gateway_configuration_sha256=content_digest(g),enrollment_sha256=content_digest(e),
            roster_sha256=content_digest(cfg["roster"]),service_identity=me,
            provider_identity=actual,initialize=client.initialize_observation)
        relay=RoleLifecycle(client,workspace,prompts,info)
        print(json.dumps(dict(status="INDEPENDENT_ROLE_LISTENING",role=cfg["role"],
            service_identity=me,provider_identity=actual)),flush=True)
        while True:
            try: win32pipe.ConnectNamedPipe(pipe,None)
            except pywintypes.error as exc:
                if exc.winerror!=535: raise
            try:
                request=receive(pipe)
                require(sha_file(protected(path,administrator_sid))==config_sha256
                        and time.time()<e["expires_at"],"original role enrollment changed or expired")
                registry=read_ref(cfg["registry"],administrator_sid,protect=protected)
                require(isinstance(registry,list) and all(isinstance(row,dict)
                        and row.get("role")==caller_role and row.get("sid")==cfg["writer_sid"] for row in registry),
                        "original actual role caller registry required")
                with observe_connected_peer(pipe,registry,cfg["endpoint_id"]) as observe:
                    peer=observe()
                    require(peer["role"]==caller_role and peer["sid"]==cfg["writer_sid"],
                            "actual enrolled role caller required")
                    result=relay.dispatch(request)
                    require(observe()==peer,"original caller changed during role dispatch")
                response=dict(ok=True,result=result)
            except Exception:
                response=dict(ok=False,result=None)
            try:
                send(pipe,response);win32file.FlushFileBuffers(pipe)
            except (OSError,pywintypes.error): pass
            finally:
                try: win32pipe.DisconnectNamedPipe(pipe)
                except pywintypes.error: pass
    finally:
        pipe.Close()
        if client is not None:
            client.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",required=True)
    parser.add_argument("--config-sha256",required=True)
    parser.add_argument("--administrator-sid",required=True)
    args=parser.parse_args()
    serve(args.config,args.config_sha256,args.administrator_sid)


if __name__=="__main__":
    main()
