"""Optional CI smoke check with public reports only. Never persist response data."""
import sys
from datetime import date
from feeds import BASE, get, parse

try:
    day = date(2026,12,24)
    parse(day, get(f"{BASE}/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv"),
          get(f"{BASE}/content/indices/ind_close_all_{day:%d%m%Y}.csv"))
except Exception:
    sys.exit("Public report pair inaccessible or invalid. Verify runner access or configure REPORT_BASE.")
print("Public archive schema and coverage checks passed.")
