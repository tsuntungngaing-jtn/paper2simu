"""Supported Codex App Server stdio JSONL client, operator-owned isolated profile.

Only the documented lifecycle RPCs are exposed. No generic tool execution,
approvals, private reasoning capture or automatic turn replay. Protocol drift
fails closed. Official reference: https://developers.openai.com/codex/app-server
"""
import json
import hashlib
import queue
import subprocess
import threading
import time
from pathlib import Path

class AppServer:
    def __init__(self, process, *, timeout=60, protocol=None):
        self.process=process
        self.protocol=protocol
        self.last_rpc_error=None
        self.timeout=timeout
        self.inbox=queue.Queue(maxsize=256)
        self.serial=threading.RLock()
        self.seq=0
        self.events=[]
        self.workspaces={}
        self.start_observations={}
        self.broken=False
        self.reader=threading.Thread(target=self._read,daemon=True)
        self.reader.start()
        self.initialize_observation=self.rpc("initialize",{"clientInfo":{"name":"paper2simu","title":"Paper2Simu isolated gateway","version":"0.6.4-dev"}})
        self._send({"method":"initialized"})

    @classmethod
    def launch(cls,executable,*,profile,cwd,env,timeout=60,protocol=None):
        """Launch only in separately approved isolated OS account/profile.
        The caller supplies a sanitized environment, not inherited credentials.
        """
        exe=Path(executable)
        profile=Path(profile)
        cwd=Path(cwd)
        if not all(p.is_absolute() and p.exists() for p in (exe,profile,cwd)):
            raise ValueError("explicit existing executable, profile and workspace required")
        if not exe.is_file() or not profile.is_dir() or not cwd.is_dir():
            raise ValueError("invalid isolated paths")
        if profile.resolve()==cwd.resolve() or profile.resolve().is_relative_to(cwd.resolve()):
            raise ValueError("profile must be outside worker workspace")
        if not isinstance(env,dict) or env.get("CODEX_HOME")!=str(profile):
            raise ValueError("explicit isolated CODEX_HOME required")
        process=subprocess.Popen([str(exe),"app-server"],cwd=str(cwd),env=env,
                                 stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL)
        try:
            return cls(process,timeout=timeout,protocol=protocol)
        except Exception:
            # Only the child we created; never terminate unrelated processes.
            process.terminate()
            raise

    def _read(self):
        try:
            while True:
                raw=self.process.stdout.readline(2_000_001)
                if not raw or len(raw)>2_000_000:
                    raise ValueError("app-server stream closed or oversized")
                obj=json.loads(raw)
                if not isinstance(obj,dict):
                    raise ValueError("invalid JSONL message")
                # Keep only lifecycle notifications, but never ignore a server request.
                if "id" not in obj and obj.get("method") not in {"turn/started","turn/completed"}:
                    continue
                self.inbox.put(obj,timeout=2)
        except Exception:
            self.broken=True

    def _send(self,obj):
        if self.broken or self.process.poll() is not None:
            raise ConnectionError("app-server unavailable")
        self.process.stdin.write((json.dumps(obj,ensure_ascii=False)+"\n").encode())
        self.process.stdin.flush()

    def _receive(self,deadline):
        remaining=deadline-time.monotonic()
        if remaining<=0 or self.broken and self.inbox.empty():
            raise TimeoutError("app-server outcome unknown")
        try:
            obj=self.inbox.get(timeout=remaining)
        except queue.Empty:
            raise TimeoutError("app-server outcome unknown") from None
        if "method" in obj and "id" in obj:
            # Never grant a server-initiated approval or dynamic tool invocation.
            self._send({"id":obj["id"],"error":{"code":-32601,"message":"Not authorized by read-only gateway"}})
            raise PermissionError("unexpected server request")
        return obj

    def _event(self,obj):
        method=obj.get("method")
        p=obj.get("params",{})
        if method in {"turn/started","turn/completed"}:
            t=p.get("turn",{})
            self.events.append({"method":method,"threadId":p.get("threadId"),
                                "turn":{"id":t.get("id"),"status":t.get("status")}})
            if len(self.events)>2048:
                raise ValueError("lifecycle event bound exceeded")

    def rpc(self,method,params,*,deadline=None):
        if method not in {"initialize","thread/start","turn/start","thread/read","thread/turns/list"}:
            raise PermissionError("RPC not allowed")
        with self.serial:
            self.seq+=1
            ident=self.seq
            deadline=min(deadline,time.monotonic()+self.timeout) if deadline is not None else time.monotonic()+self.timeout
            if time.monotonic()>=deadline:
                raise TimeoutError("app-server outcome unknown")
            self._send({"id":ident,"method":method,"params":params})
            try:
                while True:
                    msg=self._receive(deadline)
                    if msg.get("id")==ident:
                        if "error" in msg or not isinstance(msg.get("result"),dict):
                            error=msg.get("error",{})
                            self.last_rpc_error={"method":method,"code":error.get("code") if isinstance(error,dict) else None}
                            raise ValueError("app-server RPC rejected or unsupported: "+str(self.last_rpc_error))
                        return msg["result"]
                    if "id" in msg:
                        raise ValueError("unmatched RPC response")
                    self._event(msg)
            except Exception:
                self.broken=True
                raise

    def start_thread(self,cwd):
        if self.protocol is None:
            raise PermissionError("approved generated protocol required")
        # Validate both request types before creating a persistent thread.
        self.protocol.turn_start("preflight","preflight",cwd)
        result=self.rpc("thread/start",self.protocol.thread_start(cwd))
        if result.get("approvalPolicy")!="never" or result.get("sandbox",{}).get("type")!="readOnly" or result.get("sandbox",{}).get("networkAccess") is True:
            raise PermissionError("effective read-only policy not confirmed")
        thread=result.get("thread",{})
        if not isinstance(thread.get("id"),str) or not thread["id"] or thread.get("ephemeral") is not False:
            raise ValueError("persistent actual thread required")
        self.workspaces[thread["id"]]=str(cwd)
        return thread["id"]

    def start_turn(self,thread,prompt):
        if self.protocol is None or thread not in self.workspaces:
            raise PermissionError("original approved thread required")
        r=self.rpc("turn/start",self.protocol.turn_start(thread,prompt,self.workspaces[thread]))
        turn=r.get("turn",{})
        if not isinstance(turn.get("id"),str) or not turn["id"]:
            raise ValueError("actual turn ID absent")
        self.start_observations[(thread,turn["id"])]={"thread_id":thread,"turn_id":turn["id"],"status":turn.get("status"),
                                     "input_sha256":hashlib.sha256(prompt.encode()).hexdigest()}
        return turn["id"]

    def start_observation(self,thread,turn):
        return self.start_observations.get((thread,turn))

    def read_turn(self,thread,turn):
        return self._read_unique_turn(thread,turn)

    def discover_original_turn(self,thread):
        """Read-only discovery: require a complete unique page, never start a turn."""
        return self._read_unique_turn(thread,None)

    def _read_unique_turn(self,thread,turn,*,deadline=None):
        if self.protocol is None:
            raise PermissionError("approved generated protocol required")
        r=self.rpc("thread/read",self.protocol.read(thread),deadline=deadline)
        t=r.get("thread",{})
        if t.get("id")!=thread:
            raise ValueError("thread readback mismatch")
        turns=t.get("turns",[])
        if not turns or turn is None:
            page=self.rpc("thread/turns/list",self.protocol.turns(thread),deadline=deadline)
            if page.get("nextCursor") is not None:
                raise ValueError("ambiguous multiple original turns")
            page_turns=page.get("data",[])
            if turns and (len(turns)!=1 or len(page_turns)!=1 or turns[0].get("id")!=page_turns[0].get("id")):
                raise ValueError("thread read and page disagree")
            turns=page_turns
        # Fresh threads have exactly one turn; any additional work is ambiguous.
        if len(turns)!=1 or not isinstance(turns[0].get("id"),str) or not turns[0]["id"] or (turn is not None and turns[0]["id"]!=turn):
            raise ValueError("original turn not uniquely identified")
        v=turns[0]
        turn=v["id"]
        outputs=[]
        inputs=[]
        for item in v.get("items",[]):
            if item.get("type")=="userMessage":
                content=item.get("content")
                if not isinstance(content,list) or len(content)!=1 or content[0].get("type")!="text" or not isinstance(content[0].get("text"),str):
                    raise ValueError("original user input unavailable")
                inputs.append(content[0]["text"])
            if item.get("type")=="agentMessage" and item.get("phase") not in {"commentary"} and isinstance(item.get("text"),str):
                outputs.append({"id":item.get("id"),"text":item["text"]})
        if len(inputs)!=1:
            raise ValueError("unique original user input required")
        return {"thread_id":thread,"turn_id":turn,"status":v.get("status"),"outputs":outputs,
                "input_sha256":hashlib.sha256(inputs[0].encode()).hexdigest()}

    def wait_terminal(self,thread,turn):
        """Read the persisted original turn; notifications are not durable.

        A replacement App Server need not replay old completion events.
        Never start a new thread or turn to recover an uncertain outcome.
        """
        with self.serial:
            deadline=time.monotonic()+self.timeout
            try:
                while True:
                    observed=self._read_unique_turn(thread,turn,deadline=deadline)
                    status=observed["status"]
                    if status in {"completed","failed","interrupted"}:
                        return
                    if status!="inProgress":
                        raise ValueError("original provider turn state unknown")
                    remaining=deadline-time.monotonic()
                    if remaining<=0:
                        raise TimeoutError("app-server outcome unknown")
                    time.sleep(min(0.1,remaining))
            except Exception:
                self.broken=True
                raise

    def close(self):
        # Closing the connection is not proof of terminal outcome.
        self.process.stdin.close()
        self.broken=True
