"""Change the phone date only while isolated from external networks."""

import json
import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path

GAME = "com.TornadoBear.WayOfKings"
STATE = Path(__file__).parent / ".usb" / "clock.json"


def write_state(state):
    temporary = STATE.with_suffix(".tmp")
    with temporary.open("w") as stream:
        json.dump(state, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(STATE)


def read_state():
    try:
        state = json.loads(STATE.read_text())
        return state if isinstance(state, dict) and isinstance(state.get("dirty"), bool) else {"dirty": True}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"dirty": True}


def root(phone):
    # a cold start opens at home instead of the search page or popover the last reset left behind
    phone.request("POST", "/wda/apps/terminate", {"bundleId": "com.apple.Preferences"})
    phone.activate("com.apple.Preferences")
    for _ in range(8):
        nodes = phone.nodes()
        names = {n.get("name") for n in nodes}
        if "com.apple.settings.airplaneMode" in names:
            return
        for name in ("PopoverDismissRegion", "close", "BackButton"):
            if name in names:
                phone.click(name)
                break
        else:
            if any(n.get("type") == "XCUIElementTypeNavigationBar" and n.get("name") == "Settings" for n in nodes):
                phone.touch((.5, .3), (.5, .8))
            else:
                raise RuntimeError("Cannot navigate to the Settings root")
    raise RuntimeError("Settings navigation did not reach the root")


def offline(phone):
    root(phone)
    phone.switch("com.apple.settings.airplaneMode", True)
    nodes = phone.nodes()
    airplane = any(n.get("name") == "com.apple.settings.airplaneMode" and n.get("value") == "1" for n in nodes)
    wifi = any(n.get("name") == "com.apple.settings.wifi" and n.get("label") == "Wi-Fi, Off" for n in nodes)
    if not (airplane and wifi):
        raise RuntimeError("Cannot verify that Airplane Mode is on and Wi-Fi is off")


def date_page(phone):
    phone.click("Search")
    element = phone.element("Search", "XCUIElementTypeSearchField")
    phone.request("POST", f"/element/{element}/clear", {})
    phone.request("POST", f"/element/{element}/value", {"value": ["Date & Time"]})
    time.sleep(.3)
    phone.click("Date & Time")


def shown_date(frame):
    found = frame.find(r"[A-Z][a-z]{2} \d{1,2}, \d{4}")
    if not found:
        raise RuntimeError("Cannot read the phone date")
    return datetime.strptime(found.value, "%b %d, %Y").date(), found


def set_date(phone):
    state = read_state() if STATE.exists() else {}
    state["dirty"] = True
    write_state(state)
    offline(phone)
    phone.request("POST", "/wda/apps/terminate", {"bundleId": GAME})
    date_page(phone)
    phone.switch("Set Time Automatically", False)
    current, label = shown_date(phone.frame())
    target = current + timedelta(days=1)
    print(f"Phone date is {current}; advancing to {target}", flush=True)
    phone.touch((label.x, label.y))
    month = datetime.strptime(phone.value("Month"), "%B %Y").date()
    delta = (target.year - month.year) * 12 + target.month - month.month
    for _ in range(abs(delta)):
        phone.click("DatePicker.NextMonth" if delta > 0 else "DatePicker.PreviousMonth")
    label = target.strftime("%A, %B ") + str(target.day)
    names = {n.get("name") for n in phone.nodes()}
    if "Today, " + label in names:
        label = "Today, " + label
    phone.click(label)
    phone.click("PopoverDismissRegion")
    actual, _ = shown_date(phone.frame())
    if actual != target:
        raise RuntimeError(f"Phone date is {actual}, expected {target}")
    state["current_date"] = actual.isoformat()
    write_state(state)
    return actual


def restore(phone):
    state = read_state() if STATE.exists() else {"dirty": True}
    state["dirty"] = True
    write_state(state)
    offline(phone)
    phone.request("POST", "/wda/apps/terminate", {"bundleId": GAME})
    date_page(phone)
    actual, _ = shown_date(phone.frame())
    if actual != date.today():
        phone.switch("Set Time Automatically", True)
        phone.switch("Set Time Automatically", False)
        actual, _ = shown_date(phone.frame())
    if actual != date.today():
        raise RuntimeError("Automatic-time reset did not restore the actual date; phone remains offline")
    state["dirty"] = False
    state["current_date"] = actual.isoformat()
    write_state(state)
    root(phone)
    phone.switch("com.apple.settings.airplaneMode", False)
