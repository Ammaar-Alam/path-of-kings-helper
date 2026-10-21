"""Run offline raids, reading the screen again after every action."""

import re
import time
from dataclasses import dataclass

import clock
from helper import Frame
from phone import Phone


@dataclass(frozen=True)
class Action:
    kind: str
    point: tuple[float, float] | None = None


def progress(frame: Frame):
    current = frame.find("CURRENT")
    fraction = frame.find(r"\d+/\d+", top=.5, bottom=.75)
    if not current or not fraction:
        return None
    maps = []
    for word in frame.words:
        name = word.value.translate(str.maketrans({"М": "M", "А": "A", "Р": "P"}))
        if match := re.fullmatch(r"MAP\s*(\d+)", name, re.I):
            maps.append((abs(word.y - current.y), int(match[1])))
    points, total = map(int, fraction.value.split("/"))
    if not maps or min(maps)[0] > .12 or points > total:
        return None
    return min(maps)[1], points, total


def advanced(before, after):
    return after is not None and (after[0] > before[0] or (after[0] == before[0] and after[1] - before[1] >= 5))


def decide(frame: Frame) -> Action:
    text = " ".join(w.value for w in frame.words)
    if re.search(r"Apple Pay|Double.Click to Pay|Confirm Purchase|Pay with Passcode", text, re.I):
        return Action("stop")
    if "enjoy playing offline" in text and (ok := frame.find("OK")):
        return Action("tap", (ok.x, ok.y))
    if frame.find("HERO SUMMON", top=.1, bottom=.3):
        if (cancel := frame.find("CANCEL", top=.85, bottom=.96)) and .35 < cancel.x < .65:
            return Action("tap", (cancel.x, cancel.y))
        return Action("wait")
    price = r"[$€£]\s*\d+[.,]\d{2}(?![\w.])"
    if frame.find("NEW GEAR FOUND!") and (discard := frame.find("Discard", top=.5)) and discard.x < .4:
        if any(w.x < .45 and w.y > .5 and re.search(price, w.value) for w in frame.words):
            return Action("stop")
        return Action("discard")
    if re.search(price, text, re.I):
        return Action("stop")
    if frame.find("GOLD BLESSING", top=.1, bottom=.3):
        if (skip := frame.find("SKIP", top=.65, bottom=.85)) and skip.x < .4 and frame.find("SWIPE to decide", top=.85):
            return Action("left")
        return Action("wait")
    if (button := frame.find("COLLECT", top=.75, bottom=.95)) and re.search(r"\bYOUR\s+REWARD\b", text, re.I):
        return Action("tap", (button.x, button.y))
    if frame.find("Tap to select", top=.85):
        options = sorted((w for w in frame.words if .6 < w.y < .8 and .12 < w.x < .88), key=lambda w: w.x)
        if (len(options) == 3 and options[0].x < .35 and .4 < options[1].x < .6
                and options[2].x > .65 and max(w.y for w in options) - min(w.y for w in options) < .04):
            return Action("tap", (options[0].x, options[0].y))
        return Action("wait")
    if frame.find("PICK YOUR TEAM POWERUP"):
        if frame.find("SWIPE to decide", top=.85):
            return Action("left")
        return Action("wait")
    if frame.find(r"SPARE or KILL\?") and frame.find("Spare", top=.5):
        return Action("spare")
    if "A rival player stole their castle" in text and frame.find("Run", top=.5):
        return Action("invite")
    if frame.find("SPECIAL ENCOUNTER!") and frame.find("Run", top=.5):
        return Action("left")
    if button := frame.find("CONTINUE", top=.7):
        return Action("continue", (button.x, button.y))
    if frame.find("CURRENT") and frame.find("Map Loot"):
        position = progress(frame)
        if position is None:
            return Action("wait")
        chest_text = " ".join(w.value for w in frame.words if .7 < w.y < .85)
        if re.search(r"refresh\s*in", chest_text, re.I):
            return Action("reset")
        if position[0] >= 14 and position[1] >= position[2]:
            return Action("stop")
        if button := frame.find(r"P[UV]P\s*RAID", top=.85):
            return Action("raid", (button.x, button.y))
    if frame.find("SWIPE to decide"):
        return Action("stop")
    if frame.find("SHOP", top=.9) and frame.find("TAVERN", top=.9) and frame.find("BOSSES", top=.9):
        return Action("tap", (.5, .975))
    return Action("wait")


def run(phone: Phone, limit: int | None) -> None:
    phone.activate(clock.GAME)
    completed = 0
    raiding = False
    last_change = time.monotonic()
    previous = None
    signature = None
    attempts = resets = 0
    baseline = None
    pending = False
    map_wait = None
    while True:
        started = time.monotonic()
        frame = phone.frame()
        action = decide(frame)
        position = progress(frame)
        state = (action.kind, position)
        if state != signature:
            last_change = time.monotonic()
            attempts = 0
            signature = state
        if time.monotonic() - last_change > 180:
            frame.save("stalled")
            raise RuntimeError("No confirmed screen transition for three minutes")
        if action.kind != previous:
            print(f"{time.strftime('%H:%M:%S')} {action.kind} | {completed} rewards", flush=True)
            if action.kind != "wait":
                frame.save(action.kind)
            previous = action.kind
        if position is not None:
            if pending:
                if baseline is not None and advanced(baseline, position):
                    completed += 1
                    resets = 0
                    pending = False
                    map_wait = None
                    print(f"Verified map {position[0]}: {position[1]}/{position[2]}", flush=True)
                else:
                    map_wait = map_wait or time.monotonic()
                    if time.monotonic() - map_wait > 5:
                        frame.save("no-progress")
                        raise RuntimeError("Raid reward did not advance map progress")
                    time.sleep(.2)
                    continue
            if limit is not None and completed >= limit:
                frame.save("verified-progress")
                print("Map:", " | ".join(w.value for w in frame.words), flush=True)
                return
        if action.kind == "stop":
            raise RuntimeError("Unrecognized choice, purchase screen, or prestige reached; inspect captures/stop.png")
        if action.kind != "wait":
            attempts += 1
            if attempts > 5:
                frame.save("stalled")
                raise RuntimeError(f"The {action.kind} action did not change the screen")
            if action.kind == "reset":
                resets += 1
                if resets > 3:
                    raise RuntimeError("Three offline date resets did not unlock reward chests")
                new_date = clock.set_date(phone)
                print(f"Offline reset to {new_date}", flush=True)
                phone.request("POST", "/wda/apps/launch", {"bundleId": clock.GAME, "shouldWaitForQuiescence": False})
                raiding = False
                baseline = position
            elif action.kind in ("left", "spare", "discard", "invite"):
                enter_invite = action.kind == "invite" and baseline is not None
                if action.kind == "invite":
                    raiding = enter_invite
                if phone.touch((.5, .65), (.82 if enter_invite else .14, .65)) is False:
                    continue
                if action.kind == "discard":
                    phone.touch((.5, .975))
            else:
                if action.kind == "raid":
                    raiding = True
                    baseline = position
                if action.kind == "continue" and raiding:
                    pending = True
                    raiding = False
                if phone.touch(action.point) is False:
                    continue
        time.sleep(max(0, .35 - (time.monotonic() - started)))
