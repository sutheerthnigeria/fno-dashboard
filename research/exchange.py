"""Compare same-session exchange reports by ISIN. Never splice venue histories."""
import io
import math
import os
import re
import zipfile

from feeds import get, records


def quotes(raw, session, venue):
    if raw.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files = [f for f in z.infolist() if f.filename.lower().endswith(".csv")]
            if len(files)!=1 or files[0].file_size>50_000_000:
                raise ValueError("Expected one daily CSV")
            raw = z.read(files[0])
    valid, ambiguous = {}, set()
    for row in records(raw):
        if row["TRADDT"] != session or row["SRC"].upper() != venue:
            raise ValueError("Wrong exchange or date")
        isin = row.get("ISIN","")
        if not re.fullmatch("IN[A-Z0-9]{9}[0-9]",isin):
            continue
        if venue=="NSE" and row["SCTYSRS"]!="EQ":
            continue
        price, volume = float(row["CLSPRIC"]), float(row["TTLTRADGVOL"])
        if not (math.isfinite(price) and math.isfinite(volume) and price>0 and volume>0):
            continue
        if isin in valid:
            ambiguous.add(isin)
        valid[isin] = (row["TCKRSYMB"], price, volume)
    return {k:v for k,v in valid.items() if k not in ambiguous}


def compare(day, nse, bse):
    a = quotes(nse,day["date"],"NSE")
    b = quotes(bse,day["date"],"BSE")
    pairs = []
    for isin in sorted(a.keys() & b.keys()):
        symbol, close, volume = a[isin]
        other, price, traded = b[isin]
        bar = day["bars"].get(symbol)
        if not bar or abs(bar[3]-close)>.011:
            continue
        pairs.append(dict(symbol=symbol, bse=other, close=close, price=price,
                          spread=round((price/close-1)*100,3), volume=traded,
                          share=round(100*traded/(traded+volume),1)))
    if not pairs:
        raise ValueError("No comparable securities")
    return sorted(pairs,key=lambda r:-abs(r["spread"]))


def crosscheck(day, warnings):
    base = os.getenv("EXCHANGE_BASE","").rstrip("/")
    if not base:
        warnings.append("BSE comparison not configured")
        return []
    def report(venue):
        stamp = day["date"].replace("-","")
        name = f"BhavCopy_{venue}_CM_0_0_0_{stamp}_F_0000.csv.zip"
        return get(f"{base}/{name}",os.environ["EXCHANGE_TOKEN"])
    try:
        pairs = compare(day,report("NSE"),report("BSE"))
        if len(pairs)<len(day["bars"])*.5:
            warnings.append("Low cross-exchange coverage")
        return pairs
    except Exception:
        warnings.append("BSE comparison failed · check file dates, format and access")
        return []
