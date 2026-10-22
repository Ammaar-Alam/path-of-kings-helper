"""Run offline raids, reading the screen again after every action."""

import re
import time
from dataclasses import dataclass

import clock
from helper import Frame, power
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
        name = word.value.translate(str.maketrans({"М": "M", "А": "A", "Р": "P", "З": "3", "О": "0", "O": "0"}))
        if match := re.fullmatch(r"MAP\s*(\d+)", name, re.I):
            maps.append((abs(word.y - current.y), int(match[1])))
    points, total = map(int, fraction.value.split("/"))
    if not maps or min(maps)[0] > .12 or points > total:
        return None
    return min(maps)[1], points, total


def advanced(before, after):
    return after is not None and (after[0] > before[0] or (after[0] == before[0] and after[1] - before[1] >= 5))


PAYMENT = r"Apple Pay|Double.Click to Pay|Confirm Purchase|Pay with Passcode"


def popup(frame: Frame, text: str) -> Action | None:
    """Prompts that can cover either mode, checked after the payment sheet."""
    if "enjoy playing offline" in text and (ok := frame.find("OK")):
        return Action("tap", (ok.x, ok.y))
    # paid offers like Hero Summon and Clan Contracts share a free centered Cancel
    if (cancel := frame.find("CANCEL", top=.85, bottom=.96)) and .35 < cancel.x < .65:
        return Action("tap", (cancel.x, cancel.y))
    if frame.find("HERO SUMMON", top=.1, bottom=.3):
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
    # Run is always the left swipe, its label often misreads
    if frame.find("SPECIAL ENCOUNTER!", bottom=.3):
        return Action("left" if frame.find("SWIPE to decide", top=.85) else "wait")
    return None


BOOSTS = ["damage", "health", "dodge|combo", "armor"]


def boost(name: str) -> int:
    """Powerup priority, lower is better."""
    return next((i for i, pattern in enumerate(BOOSTS) if re.search(pattern, name, re.I)), len(BOOSTS))


def decide(frame: Frame) -> Action:
    text = " ".join(w.value for w in frame.words)
    if re.search(PAYMENT, text, re.I):
        return Action("stop")
    if action := popup(frame, text):
        return action
    if frame.find("Tap to select", top=.85):
        options = sorted((w for w in frame.words if .6 < w.y < .8 and .12 < w.x < .88), key=lambda w: w.x)
        if (len(options) == 3 and options[0].x < .35 and .4 < options[1].x < .6
                and options[2].x > .65 and max(w.y for w in options) - min(w.y for w in options) < .04):
            return Action("tap", (options[0].x, options[0].y))
        return Action("wait")
    if frame.find("PICK YOUR TEAM POWERUP"):
        if not frame.find("SWIPE to decide", top=.85):
            return Action("wait")
        # an unread stat ranks last, so a misread never waits and only ever swipes toward a better stat
        left, right = (min((boost(w.value) for w in frame.words if .68 < w.y < .78 and side(w.x)), default=len(BOOSTS))
                       for side in (lambda x: x < .45, lambda x: x > .55))
        return Action("right" if right < left else "left")
    if frame.find(r"SPARE or KILL\?") and frame.find("Spare", top=.5):
        return Action("spare")
    if re.search(r"rival\s*player\s*stole\s*their\s*castle", text, re.I):
        return Action("invite" if frame.find("SWIPE to decide", top=.85) else "wait")
    if button := frame.find("CONTINUE", top=.7):
        return Action("continue", (button.x, button.y))
    if frame.find("CURRENT") and frame.find("Map Loot"):
        # the corner button reads Complete Map 14 until prestige unlocks
        if (button := frame.find("PRESTIGE", top=.85)) and button.x > .7 and frame.find("Available", top=.9):
            return Action("prestige", (button.x, button.y))
        position = progress(frame)
        if position is None:
            return Action("wait")
        chest_text = " ".join(w.value for w in frame.words if .7 < w.y < .85)
        if re.search(r"refresh\s*in", chest_text, re.I):
            return Action("reset")
        if button := frame.find(r"P[UV]P\s*RAID", top=.85):
            return Action("raid", (button.x, button.y))
    # the prestige screen's own green button, the map screen only shows it in the corner
    elif (button := frame.find("PRESTIGE!?", top=.55)) and .3 < button.x < .7:
        return Action("prestige", (button.x, button.y))
    if frame.find("SWIPE to decide"):
        return Action("stop")
    if frame.find("SHOP", top=.9) and frame.find("TAVERN", top=.9) and frame.find("BOSSES", top=.9):
        return Action("tap", (.5, .975))
    return Action("wait")


def decide_ranked(frame: Frame) -> Action:
    text = " ".join(w.value for w in frame.words)
    if re.search(PAYMENT, text, re.I):
        return Action("stop")
    if frame.find("PICK FROM YOUR COLLECTION"):
        return Action("wait" if frame.find("HERO PLACED") else "pick")
    if button := frame.find("CONTINUE", top=.7):
        return Action("continue", (button.x, button.y))
    # the ladder can misread as a price, so climb animations come before popups
    if frame.find("VICTORY", bottom=.3) or frame.find("CONTINUING CLIMB") or frame.find("RANKED CLIMB"):
        return Action("wait")
    if action := popup(frame, text):
        return action
    if frame.find("CLIMB THE RANKS"):
        energy = frame.find(r"\d+/\d+", bottom=.12)
        if energy is None:
            return Action("wait")
        if int(energy.value.split("/")[0]) < 30:
            return Action("reset")
        if (button := frame.find("30", top=.75, bottom=.87)) and button.x < .6:
            return Action("climb", (button.x, button.y))
        return Action("wait")
    if frame.find("SHOP", top=.9) and frame.find("BOSSES", top=.9) and (tab := frame.find(r"[RA]ANK", top=.9)):
        return Action("tap", (tab.x, tab.y))
    # the raid map hides the tab bar, its unlabeled X in the corner goes back to it
    if frame.find("CURRENT") and frame.find("Map Loot") and frame.find(r"P[UV]P\s*RAID", top=.85):
        return Action("tap", (.11, .925))
    if frame.find("SWIPE to decide"):
        return Action("stop")
    return Action("wait")


def opponent(frame: Frame) -> int | None:
    """Rank shown above the opposing team, the # often reads as another symbol."""
    if not frame.find("Your Team", top=.65):
        return None
    label = frame.find(r"[#·₩]\s*\d{1,3}", top=.08, bottom=.17)
    return int(re.sub(r"\D", "", label.value)) if label and .45 < label.x < .55 else None


def climb(phone: Phone) -> None:
    """Climb the ranked ladder, picking the strongest offered hero, until #1 is beaten."""
    phone.activate(clock.GAME)
    wins = resets = attempts = 0
    rival = previous = signature = picked = None
    won = False
    last_change = picked_at = time.monotonic()
    while True:
        started = time.monotonic()
        frame = phone.frame()
        action = decide_ranked(frame)
        counter = frame.find(r"[0-3]/3", top=.75, bottom=.85)
        state = (action.kind, rival, counter and counter.value)
        if state != signature:
            last_change = time.monotonic()
            attempts = 0
            signature = state
        if time.monotonic() - last_change > 180:
            frame.save("stalled")
            raise RuntimeError("No confirmed screen transition for three minutes")
        if (seen := opponent(frame)) is not None and seen != rival:
            rival = seen
            won = False
            print(f"{time.strftime('%H:%M:%S')} opponent #{rival} | {wins} wins", flush=True)
        if frame.find("VICTORY", bottom=.3) and not won and rival is not None:
            won = True
            wins += 1
            print(f"{time.strftime('%H:%M:%S')} beat #{rival} | {wins} wins", flush=True)
            if rival == 1:
                frame.save("rank-1")
                return
        if action.kind != previous:
            print(f"{time.strftime('%H:%M:%S')} {action.kind} | {wins} wins", flush=True)
            if action.kind != "wait":
                frame.save(action.kind)
            previous = action.kind
        if action.kind == "stop":
            raise RuntimeError("Unrecognized choice or purchase screen; inspect captures/stop.png")
        if action.kind == "pick":
            # the counter holds still while the placed hero animates, retap only if the tap was lost
            if counter is None or (counter.value == picked and time.monotonic() - picked_at < 5):
                action = Action("wait")
            else:
                cards = [(power(frame, x), x) for x in (.215, .5, .785)]
                if any(value is None for value, _ in cards):
                    action = Action("wait")
                else:
                    best, x = max(cards)
                    print(f"Picking {best / 1e6:.2f}M of {', '.join(f'{v / 1e6:.2f}M' for v, _ in cards)}", flush=True)
                    picked, picked_at = counter.value, time.monotonic()
                    action = Action("tap", (x, .47))
        if action.kind != "wait":
            attempts += 1
            if attempts > 5:
                frame.save("stalled")
                raise RuntimeError(f"The {action.kind} action did not change the screen")
            if action.kind == "reset":
                resets += 1
                if resets > 2:
                    raise RuntimeError("Offline date resets did not refill ranked energy")
                print(f"Offline reset to {clock.set_date(phone)}", flush=True)
                phone.request("POST", "/wda/apps/launch", {"bundleId": clock.GAME, "shouldWaitForQuiescence": False})
            elif action.kind in ("left", "discard"):
                phone.touch((.5, .65), (.14, .65))
            else:
                if action.kind == "climb":
                    resets = 0
                phone.touch(action.point)
        time.sleep(max(0, .35 - (time.monotonic() - started)))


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
                # finishing map 14 resets its bar to 0 and unlocks prestige instead of advancing
                if baseline is not None and (advanced(baseline, position) or action.kind == "prestige"):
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
            elif action.kind in ("left", "right", "spare", "discard", "invite"):
                enter_invite = action.kind == "invite" and baseline is not None
                if action.kind == "invite":
                    raiding = enter_invite
                if phone.touch((.5, .65), (.82 if enter_invite or action.kind == "right" else .14, .65)) is False:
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
