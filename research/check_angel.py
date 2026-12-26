"""Account-safe historical smoke test. No price, token, response or exception logging."""
from datetime import datetime, timedelta
import os
import sys
import time
import requests

import angel
from upstox import IST, valid


def check():
    if not all(os.environ.get(k) for k in angel.SECRETS):
        return "missing_configuration"
    end = datetime.now(IST).date()-timedelta(days=1)
    start = end-timedelta(days=14)
    try:
        # Only check transport on the broker's documented HTTPS origin.
        with requests.get("https://apiconnect.angelone.in/",timeout=(12,18),allow_redirects=False,stream=True) as res:
            if res.status_code in (429,502,503,504):
                return "broker_unavailable"
    except requests.ConnectTimeout:
        return "origin_connect_timeout"
    except requests.ReadTimeout:
        return "origin_read_timeout"
    except requests.RequestException:
        return "origin_connection_error"
    print("Broker HTTPS reachable")
    with angel.private_sdk():
        from smartapi_auth import login
        try:
            from SmartApi import SmartConnect
            SmartConnect._default_timeout = 20
            if time.time()%30 > 12:
                time.sleep(31-time.time()%30)
            client = login()
        except (Exception,SystemExit) as exc:
            if isinstance(exc,requests.ConnectTimeout):
                return "login_connect_timeout"
            if isinstance(exc,requests.ReadTimeout):
                return "login_read_timeout"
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
    for category,terms in [
        ("dependency_error",("missing dependency","no module named")),
        ("throttled",("rate limit","too many","exceeding access","exceeding allowed","access rate")),
        ("network_timeout",("timeout","timed out")),
        ("network_error",("httpsconnectionpool","connectionerror","sslerror","dns failure")),
        ("blocked",("access denied","forbidden","request rejected","not authorized","not authorised","blocked","403 forbidden")),
        ("otp_rejected",("totp","one time password","otp invalid")),
        ("credentials_rejected",("invalid pin","invalid mpin","wrong pin","invalid password","invalid client","invalid user","invalid api key","invalid api-key")),
        ("ip_restricted",("whitelisted ip","ip mismatch","ip validation","source ip","registered ip","ip not allowed","ip restriction","ip blocked","ip is not allowed")),
        ("session_rejected",("invalid token","token expired","session expired")),
        ("service_unavailable",("something went wrong","service unavailable","internal server error","bad gateway","try after some time")),
        ("sdk_response_error",("couldn't parse","not subscriptable","non-json","invalid response","no attribute")),
    ]:
        if any(t in message for t in terms):
            return category
    if isinstance(error,SystemExit):
        return "login_rejected"
    if isinstance(error,(KeyError,TypeError,AttributeError)):
        return "unexpected_response"
    if isinstance(error,ImportError):
        return "dependency_error"
    return fallback


if __name__=="__main__":
    sys.path.insert(0,str(angel.ROOT/"pipeline"))
    try:
        outcome = check()
    except (Exception,SystemExit):
        outcome = "setup_failed"
    print("Angel check:",outcome)
    sys.exit(0 if outcome=="historical_pass" else 1)
