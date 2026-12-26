"""Optional real app-server test with a temporary home, no model turns."""
import json,os,queue,shutil,subprocess,threading
from server.host_archive import bind_archive


def exercise(root,accepted,key,stop):
    exe=shutil.which("codex.exe")
    home=root/"isolated-client"
    home.mkdir()
    td=str(home)
    env=dict(os.environ,CODEX_HOME=td)
    for k in list(env):
        if "API_KEY" in k or k.startswith("CODEX_THREAD"):env.pop(k)
    p=subprocess.Popen([exe,'app-server'],cwd=td,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8")
    q=queue.Queue()
    def pump():
        for line in p.stdout:q.put(json.loads(line))
    threading.Thread(target=pump,daemon=True).start()
    events=[];callbacks=[]
    def send(method,params,i=None):
        d=dict(method=method,params=params)
        if i is not None:d["id"]=i
        p.stdin.write(json.dumps(d)+"\n");p.stdin.flush()
        if i is not None:
            while True:
                m=q.get(timeout=8)
                if m.get("id")==i:
                    if 'error' in m:raise Exception(method,str(m['error']).replace(td,'...')[:140])
                    return m['result']
                events.append(m)
                for cb in callbacks:cb(m)
    try:
        send("initialize",dict(clientInfo=dict(name="local_audit",title="Local audit",version="1"),capabilities=dict(experimentalApi=True)),1)
        send("initialized",{})
        ids=[]
        for i in range(2):
            a=send('thread/start',dict(cwd=td,ephemeral=False,approvalPolicy='never',sandbox='read-only'),2+i*2)['thread']['id']
            ids.append(a)
            send('thread/inject_items',dict(threadId=a,items=[dict(type='message',role='user',content=[dict(type='input_text',text='Local synthetic test record')])]),3+i*2)
        replies=[]
        def call(**kwargs):
            replies.append(stop(**kwargs))
            return replies[-1]
        bind_archive(callbacks.append,ids[0],"a",key,accepted,call)
        send('thread/archive',dict(threadId=ids[1]),6)
        assert not replies
        b=send("thread/read",dict(threadId=ids[0],includeTurns=False),7)
        assert b["thread"]["id"]==ids[0]
        archive=[m['params'] for m in events if m.get("method")=="thread/archived"]
        assert archive==[dict(threadId=ids[1])] and not replies
        send("thread/archive",dict(threadId=ids[0]),8)
        send("thread/list",dict(limit=1),9)
        assert len(replies)==1 and replies[0]["state"]=="STOP_REQUESTED"
    finally:
        p.stdin.close()
        try:p.wait(timeout=4)
        except subprocess.TimeoutExpired:p.terminate();p.wait()
