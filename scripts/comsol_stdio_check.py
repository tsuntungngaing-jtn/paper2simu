"""One-shot metadata check on a private stdio channel. No native session."""
import asyncio,json,os,sys,tempfile,datetime
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def verify(root,version,build):
    root=Path(root).resolve(strict=True)
    if not (root/'server/main.py').is_file(): raise ValueError('trusted checkout root required')
    with tempfile.TemporaryDirectory(dir=root.parent) as d:
        env=dict(os.environ,COMSOL_OUTPUT_ROOT=d,COMSOL_VERSION=build,COMSOL_ALLOW_CODE='0',PYTHONNOUSERSITE='1')
        p=StdioServerParameters(command=sys.executable,args=['-m','server.main','serve','--transport','stdio','--expected-version',version],env=env,cwd=root)
        with tempfile.TemporaryFile(mode="w+",encoding="utf-8",errors="replace") as log:
            await read_probe(p,root,version,log)

async def read_probe(p,root,version,log):
    async with stdio_client(p,errlog=log) as (r,w):
        async with ClientSession(r,w) as s:
            hello=await s.initialize()
            tools=await s.list_tools()
            res=await s.call_tool('comsol_doctor',{})
            info=res.structuredContent or json.loads(res.content[0].text)
            if res.isError or not info.get('success') or info.get('paper2simu_version')!=version:
                raise RuntimeError(info.get('error','unexpected doctor response'))
            if Path(info['runtime_root']).resolve()!=root: raise RuntimeError('runtime path mismatch')
            log.seek(0)
            messages=log.read()
            if "JVM preparation failed" in messages:
                raise RuntimeError("JVM preparation failed despite metadata discovery")
            print(json.dumps(dict(time=datetime.datetime.now().astimezone().isoformat(),transport='stdio',jvm_start_logged='Java virtual machine has started' in messages,protocol=hello.protocolVersion,
                tools=len(tools.tools),solver_started=False,session_attached=False,
                doctor={k:info.get(k) for k in ('runtime_id','runtime_root','python_executable','runtime_source_sha256','success','paper2simu_version','comsol_root','license_checked','native_session_verified')}),indent=2),flush=True)
if __name__=='__main__':
    asyncio.run(asyncio.wait_for(verify(*sys.argv[1:]),60))
