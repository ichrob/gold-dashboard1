#!/usr/bin/env python3
"""Read-only Appium check of Bob Handy's production-device tools page.
Requires a local Appium UiAutomator2 server and an explicitly connected device.
Never opens or controls DEGIRO; no screenshots, page source, clicks or input.
"""
import argparse
import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

APP = "ch.bob.degirocompanion.stable"
ACTIVITY = "ch.bob.degirocompanion.LocalAutomationToolsActivity"
URL = "http://127.0.0.1:4723"
MARKERS = ("bob_tools_title", "bob_tools_automate", "bob_tools_autoinput",
           "bob_tools_voiceaccess", "bob_tools_appium")
ELEMENT_KEY = "element-6066-11e4-a52e-4f735466cecf"

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

opener = build_opener(ProxyHandler({}), NoRedirect())

def request(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = Request(URL + path, data=data, method=method,
                  headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=45) as res:
        return json.load(res)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="Explicit USB-connected Android device ID")
    args = parser.parse_args()
    session = None
    try:
        if request("GET", "/status").get("value", {}).get("ready") is not True:
            print("APPIUM_NOT_READY")
            return 2
        caps = {
            "platformName": "Android", "appium:automationName": "UiAutomator2",
            "appium:udid": args.device, "appium:appPackage": APP,
            "appium:appActivity": "ch.bob.degirocompanion.MainActivity",
            "appium:autoLaunch": False, "appium:noReset": True,
            "appium:dontStopAppOnReset": True, "appium:autoGrantPermissions": False,
            "appium:newCommandTimeout": 60, "appium:printPageSourceOnFindFailure": False,
        }
        response = request("POST", "/session", {"capabilities": {"alwaysMatch": caps}})
        session = response["value"]["sessionId"]
        base = "/session/" + session

        def focused_tools():
            pkg = request("POST", base + "/execute/sync",
                          {"script": "mobile: getCurrentPackage", "args": []})["value"]
            if pkg != APP:
                return False
            activity = request("POST", base + "/execute/sync",
                               {"script": "mobile: getCurrentActivity", "args": []})["value"]
            return activity in (ACTIVITY, ".LocalAutomationToolsActivity")

        results = {}
        for marker in MARKERS:
            if not focused_tools():
                print("ABORTED: open Bob Handy > Entwickler > Android-Werkzeuge personally.")
                return 2
            # Markers are fixed Bob-specific resource identifiers.
            # A found element is not clicked and its contents are not read.
            try:
                found = request("POST", base + "/element",
                                {"using": "id", "value": APP + ":id/" + marker})["value"]
                results[marker] = bool(found.get(ELEMENT_KEY))
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                results[marker] = False
        if not focused_tools():
            print("ABORTED: foreground changed.")
            return 2
        print(json.dumps({"scope": "BOB_TOOLS_ONLY", "markers": results,
                          "broker_actions": 0}, ensure_ascii=False))
        return 0 if all(results.values()) else 1
    except Exception as exc:
        # Error type only: server messages may contain device or UI information.
        print("DIAGNOSTIC_ERROR: " + type(exc).__name__, file=sys.stderr)
        return 2
    finally:
        if session:
            try:
                request("DELETE", "/session/" + session)
            except Exception:
                print("SESSION_CLOSE_UNVERIFIED", file=sys.stderr)

if __name__ == "__main__":
    sys.exit(main())
