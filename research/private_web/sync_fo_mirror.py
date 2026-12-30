"""Refresh the existing public F&O dashboard mirror. Never uploads data."""
import base64
import hashlib
import io
import json
import os
import subprocess
import tarfile
import urllib.request
from pathlib import Path

MIRROR=Path("/home/deploy/fo-dashboard-mirror")
ASSETS=Path("/home/deploy/private-research/fo-assets")
ORIGIN="https://github.com/sutheerthnigeria/fno-dashboard.git"


def fetch(url,limit):
    with urllib.request.urlopen(url,timeout=45) as response:
        data=response.read(limit+1)
    if len(data)>limit:
        raise ValueError("Response too large")
    return data


def main():
    os.umask(0o077)
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0")
    def git(*args):
        return subprocess.run(["git","-C",str(MIRROR),*args],check=True,
                              env=env,capture_output=True,text=True).stdout.strip()
    if git("remote","get-url","origin")!=ORIGIN or git("branch","--show-current")!="main":
        raise ValueError("Unexpected mirror origin or branch")
    if git("status","--porcelain"):
        raise ValueError("Mirror has local changes")
    git("pull","--ff-only","origin","main")
    ASSETS.mkdir(exist_ok=True,mode=0o700)
    js=ASSETS/"echarts.min.js"
    if not js.exists():
        meta=json.loads(fetch("https://registry.npmjs.org/echarts/5.5.1",100_000))
        archive=fetch(meta["dist"]["tarball"],40_000_000)
        expected=meta["dist"]["integrity"]
        actual="sha512-"+base64.b64encode(hashlib.sha512(archive).digest()).decode()
        if actual!=expected:
            raise ValueError("ECharts integrity mismatch")
        with tarfile.open(fileobj=io.BytesIO(archive),mode="r:gz") as package:
            for name,target in (("package/dist/echarts.min.js",js),
                                ("package/LICENSE",ASSETS/"ECHARTS-LICENSE")):
                member=package.extractfile(name)
                if member is None:
                    raise ValueError("Missing package asset")
                target.write_bytes(member.read())
    print("F&O mirror",git("rev-parse","--short","HEAD"),flush=True)


if __name__=="__main__":
    main()
