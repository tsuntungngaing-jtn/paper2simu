"""Compile and inspect the installed official COMSOL Java API. No MCP or MPh."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

SOURCES = ("EditableMph.java", "NativeRecipe.java", "NativeComsol.java")


def java_environment(root, cores=1):
    if type(cores) is not int or not 1 <= cores <= (os.cpu_count() or 1):
        raise ValueError("bounded CPU count required")
    env = {k:v for k,v in os.environ.items() if k.upper() not in {
        'CLASSPATH','JAVA_TOOL_OPTIONS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','JDK_JAVAC_OPTIONS'}}
    env['COMSOL_NUM_THREADS'] = str(cores)
    env['PATH'] = str(Path(root) / 'bin' / 'win64') + os.pathsep + env.get('PATH','')
    return env


def tools(root):
    root = Path(root).resolve(strict=True)
    java = root / 'java' / 'win64' / 'jre' / 'bin'
    if not (root / 'plugins').is_dir() or not all((java / name).is_file()
            for name in ('java.exe','javac.exe')):
        raise FileNotFoundError("trusted Windows COMSOL installation with bundled JDK required")
    return java


def sources():
    return {name: Path(__file__).with_name(name).read_bytes() for name in SOURCES}


def fingerprint(files):
    h = hashlib.sha256()
    for name in SOURCES:
        h.update(name.encode() + b'\0' + hashlib.sha256(files[name]).digest())
    return h.hexdigest()


def phase_classpath(root, target):
    """Standalone JVM only. An OSGi SLF4J bridge cannot run outside its container."""
    import zipfile
    plugins = Path(root).resolve(strict=True) / "plugins"
    jars = sorted(plugins.glob("*.jar"))
    plain = str(target)+os.pathsep+str(plugins/"*")
    if not any(j.name.startswith("org.osgi.slf4j.osgi-") for j in jars):
        return plain
    line = "Class-Path: "+" ".join(
        j.as_uri() for j in jars if not j.name.startswith("org.osgi.slf4j.osgi-"))
    path = target/"phase-classpath.jar"
    with zipfile.ZipFile(path, "x") as z:
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\n"
                   +"\r\n ".join(line[i:i+66] for i in range(0,len(line),66))+"\r\n\r\n")
    return str(target)+os.pathsep+str(path)


def compile_worker(root, target, files, *, standalone=False):
    java = tools(root)
    cp = str(Path(root).resolve(strict=True) / 'plugins' / '*')
    api = Path(root).resolve(strict=True) / 'apiplugins'
    compile_cp = str(api / '*') if api.is_dir() else cp
    names = SOURCES + (("StandaloneComsol.java",) if standalone else ())
    for name in names:
        with (target / name).open('xb') as stream:
            stream.write(files[name])
    subprocess.run([java/'javac.exe','-proc:none','-encoding','UTF-8','-cp',compile_cp,'-d',target,*names],
                   check=True, cwd=target, env=java_environment(root), timeout=90)
    return [str(java/'java.exe'), '-cp', str(target)+os.pathsep+cp]


def check(root):
    root = Path(root).resolve(strict=True)
    files = sources()
    with tempfile.TemporaryDirectory() as tmp:
        cmd = compile_worker(root, Path(tmp), files)
        for args in (['EditableMph'], ['NativeComsol','check']):
            subprocess.run(cmd+args,check=True,cwd=tmp,env=java_environment(root),timeout=30)
    result = dict(source_sha256=fingerprint(files),solver_started=False,
                  license_checked=False,desktop_edit='NOT_RUN',native_execution_authorized=False)
    print(json.dumps(result))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("multiphysics_root")
    check(parser.parse_args().multiphysics_root)
