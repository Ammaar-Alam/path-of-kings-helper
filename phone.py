"""USB WebDriverAgent commands through the localhost bridge."""

import base64
import json
import time
import xml.etree.ElementTree as ET
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from helper import recognize


class Phone:
    def __init__(self, check_connection=None):
        self.session = None
        self.check_connection = check_connection
        result = self.request("GET", "/status")
        if not result.get("sessionId"):
            result = self.request("POST", "/session", {"capabilities": {"alwaysMatch": {"shouldWaitForQuiescence": False, "shouldTerminateApp": False}}})
        self.session = result["sessionId"]
        self.request("POST", "/appium/settings", {"settings": {"waitForIdleTimeout": 0, "animationCoolOffTimeout": 0}})

    def request(self, method, path, data=None):
        prefix = f"/session/{self.session}" if self.session else ""
        request = Request("http://127.0.0.1:8100" + prefix + path,
                          data=json.dumps(data).encode() if data is not None else None,
                          headers={"Content-Type": "application/json"}, method=method)
        retryable = method == "GET" or path in ("/element", "/wda/apps/activate", "/wda/apps/launch", "/wda/apps/terminate", "/appium/settings")
        deadline = time.monotonic() + 60
        waiting = False
        while True:
            if getattr(self, "check_connection", None):
                self.check_connection()
            try:
                with urlopen(request, timeout=5 if retryable else 30) as response:
                    result = json.load(response)
                break
            except HTTPError:
                raise
            except OSError as error:
                if not retryable or time.monotonic() >= deadline:
                    raise
                if not waiting:
                    print(f"Phone runner not responding ({error}); waiting up to 60 seconds for reconnection", flush=True)
                    waiting = True
                time.sleep(.5)
        value = result.get("value")
        if isinstance(value, dict) and value.get("error"):
            raise RuntimeError(value.get("message", value["error"]))
        return result

    def activate(self, bundle):
        self.request("POST", "/wda/apps/activate", {"bundleId": bundle})

    def element(self, name, kind=None):
        predicate = f"name == {json.dumps(name)} AND visible == true"
        if kind:
            predicate += f" AND type == {json.dumps(kind)}"
        deadline = time.monotonic() + 4
        while True:
            try:
                result = self.request("POST", "/element", {"using": "predicate string", "value": predicate})["value"]
                return result["ELEMENT"]
            except HTTPError as error:
                if error.code != 404 or time.monotonic() >= deadline:
                    raise RuntimeError(f"Cannot find visible control: {name}") from error
                time.sleep(.15)

    def click(self, name):
        self.request("POST", f"/element/{self.element(name)}/click", {})
        time.sleep(.2)

    def value(self, name):
        return self.request("GET", f"/element/{self.element(name)}/attribute/value")["value"]

    def switch(self, name, on):
        element = self.element(name, "XCUIElementTypeSwitch")
        path = f"/element/{element}"
        expected = str(int(on))
        if self.request("GET", path + "/attribute/value")["value"] != expected:
            rect = self.request("GET", path + "/rect")["value"]
            size = self.window()
            # airplane mode resets the link mid-response so the value check below decides
            self.touch(((rect["x"] + rect["width"] - 30) / size["width"], (rect["y"] + rect["height"] / 2) / size["height"]))
            time.sleep(.5)
        if self.request("GET", path + "/attribute/value")["value"] != expected:
            raise RuntimeError(f"Could not set {name} to {expected}")

    def nodes(self):
        return [n.attrib for n in ET.fromstring(self.request("GET", "/source")["value"]).iter() if n.get("visible") == "true"]

    def frame(self):
        import cv2
        import numpy as np

        encoded = self.request("GET", "/screenshot")["value"]
        image = cv2.imdecode(np.frombuffer(base64.b64decode(encoded), np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("Invalid screenshot received over USB")
        return recognize(image)

    def window(self):
        # portrait only, so the size never changes during a run
        if not getattr(self, "size", None):
            self.size = self.request("GET", "/window/size")["value"]
        return self.size

    def touch(self, start, end=None):
        if any(not 0 <= n <= 1 for n in (*start, *(end or start))):
            raise ValueError("Touch coordinates must be on the phone screen")
        size = self.window()
        x, y = start[0] * size["width"], start[1] * size["height"]
        try:
            if end is None:
                self.request("POST", "/wda/tap", {"x": x, "y": y})
            else:
                self.request("POST", "/wda/dragfromtoforduration", {
                    "fromX": x, "fromY": y, "toX": end[0] * size["width"], "toY": end[1] * size["height"], "duration": .2,
                })
        except HTTPError:
            raise
        except OSError:
            print("Touch response lost; reconnecting and reading the screen before another input", flush=True)
            self.request("GET", "/status")
            return False
        return True
