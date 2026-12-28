"""Pause only the superseded private Angel scan, preserving its cron entries."""
import os
import subprocess
import time
from pathlib import Path

os.umask(0o077)
cron=subprocess.check_output(["crontab","-l"],text=True)
lines=cron.splitlines()
matches=[line for line in lines if not line.lstrip().startswith("#") and
         "/home/deploy/run-research.py" in line and "/home/deploy/private-research/scan.lock" in line]
if not matches:
    print("No active legacy private scans")
else:
    backup=Path("/home/deploy/private-research")/("cron-before-quote-priority-"+str(int(time.time()))+".txt")
    backup.write_text(cron)
    updated="\n".join("# paused for SmartAPI quote priority: "+line if line in matches else line for line in lines)+"\n"
    subprocess.run(["crontab","-"],input=updated,text=True,check=True)
    print("Paused",len(matches),"legacy private scan slots. Backup",backup)
