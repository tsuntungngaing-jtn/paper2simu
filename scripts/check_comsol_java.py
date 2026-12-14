"""Check a trusted COMSOL installation without opening a model or starting a solver."""
from pathlib import Path
import argparse
import os
import subprocess
import tempfile


def check(root):
    root = Path(root).resolve(strict=True)
    java = root / 'java' / 'win64' / 'jre' / 'bin'
    api = root / 'apiplugins'
    source = Path(__file__).with_name("EditableMph.java").resolve(strict=True)
    if not api.is_dir() or not all((java / name).is_file() for name in ('java.exe','javac.exe')):
        raise FileNotFoundError("Windows bundled Java compiler/runtime or COMSOL apiplugins missing")
    env = {k:v for k,v in os.environ.items() if k.upper() not in {
        'CLASSPATH','JAVA_TOOL_OPTIONS','_JAVA_OPTIONS','JDK_JAVA_OPTIONS','JDK_JAVAC_OPTIONS'}}
    with tempfile.TemporaryDirectory() as tmp:
        cp = str(api / '*')
        subprocess.run([java/'javac.exe','-proc:none','-encoding','UTF-8','-cp',cp,'-d',tmp,source],
                       check=True, cwd=tmp, env=env, timeout=60)
        subprocess.run([java/'java.exe','-cp',tmp+os.pathsep+cp,'EditableMph'],
                       check=True, cwd=tmp, env=env, timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("multiphysics_root")
    check(parser.parse_args().multiphysics_root)
