"""Account-safe historical smoke test. No price, token, response or exception logging."""
from datetime import datetime, timedelta
import os
import sys
import time

import angel
from upstox import IST, valid


def check():
    if not all(os.environ.get(k) for k in angel.SECRETS):
        return "missing_configuration"
    end = datetime.now(IST).date()-timedelta(days=1)
    start = end-timedelta(days=14)
    with angel.private_sdk():
        from smartapi_auth import login
        try:
            client = login()
        except (Exception,SystemExit) as exc:
            return classify(exc,"login_failed")
        for label,venue,token in (("index","NSE","99926000"),("nse","NSE","11536"),("bse","BSE","532540")):
            time.sleep(.6)
            try:
                reply = client.getCandleData(dict(exchange=venue,symboltoken=token,interval="ONE_DAY",
                                                 fromdate=f"{start} 09:00",todate=f"{end} 16:00"))
                if not reply or not reply.get("status"):
                    return classify(reply,label+"_rejected")
                bars = reply["data"]
                if not bars or not any(str(start)<=r[0][:10]<=str(end) and
                                       (r[4]>0 if label=="index" else valid(r[1:6])) for r in bars):
                    return label+"_empty"
            except Exception as exc:
                return classify(exc,label+"_failed")
    return "historical_pass"


def classify(error, fallback):
    message = str(error).lower()
    if any(s in message for s in ("static ip","ip not whitelist","ip address mismatch","invalid ip","ip is not registered")):
        return "ip_restricted"
    return fallback


if __name__=="__main__":
    sys.path.insert(0,str(angel.ROOT/"pipeline"))
    try:
        outcome = check()
    except (Exception,SystemExit):
        outcome = "setup_failed"
    print("Angel check:",outcome)
    sys.exit(0 if outcome=="historical_pass" else 1)
