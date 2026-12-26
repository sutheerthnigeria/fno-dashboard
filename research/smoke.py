"""Offline exchange adapter smoke test. No external requests or credentials."""
from exchange import compare

HEADER = "TradDt,Src,ISIN,TckrSymb,SctySrs,ClsPric,TtlTradgVol\n"
NSE = "2026-12-24,NSE,INE000A01001,DEMO,EQ,100,900\n"
BSE = "2026-12-24,BSE,INE000A01001,OTHER,A,101,100\n"
DAY = {"date":"2026-12-24","bars":{"DEMO":[100,102,99,100]}}


def sample():
    return compare(DAY,(HEADER+NSE).encode(),(HEADER+BSE).encode())


if __name__=="__main__":
    assert sample()[0]["share"]==10
    print("Offline comparison passed.")
