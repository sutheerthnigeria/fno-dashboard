"""Run one read-only derivatives probe after the shared cooldown clears.

Invoke under scan.lock. Results contain status counts only.
"""
import datetime as dt
import json
import os
import subprocess
import time
from pathlib import Path

ROOT=Path("/home/deploy/private-research")
STATUS=ROOT/"fo-smartapi-status.json"
COOLDOWN=ROOT/"rate-cooldown"


def main():
    os.umask(0o077)
    if STATUS.exists():
        return
    if COOLDOWN.exists() and float(COOLDOWN.read_text())>time.time():
        return
    # Mark the attempt before calling the broker to prevent repeated probes.
    STATUS.write_text(json.dumps({"state":"attempting"}))
    result=subprocess.run(
        ["/home/deploy/research-venv/bin/python","/home/deploy/probe_fo_smartapi.py"],
        capture_output=True,text=True,timeout=300)
    labels=("NFO daily candles","NFO full quote","Live-contract historical OI",
            "NSE option Greeks","Put/call ratio")
    checks=[]
    for line in result.stdout.splitlines():
        for label in labels:
            if line.startswith(label+" "):
                try:
                    info=json.loads(line[len(label)+1:])
                    checks.append(dict(name=label,success=info.get("success") is True,
                                       items=int(info.get("items",0))))
                except (ValueError,TypeError):
                    checks.append(dict(name=label,success=False,items=0))
    record=dict(state="complete" if len(checks)==len(labels) and all(c["success"] for c in checks) else "partial_or_failed",
                checked=dt.datetime.now(dt.timezone.utc).isoformat(),checks=checks,
                exit_code=result.returncode)
    temp=STATUS.with_suffix(".tmp")
    temp.write_text(json.dumps(record,indent=2))
    temp.replace(STATUS)


if __name__=="__main__":
    main()
