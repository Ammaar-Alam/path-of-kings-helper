"""Control window that starts the helper and follows its output."""

import base64
import json
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).parent
SIZES = ROOT / ".usb" / "maps.json"
# chest points per map seen so far, learned further as new maps show their totals
KNOWN_SIZES = {3: 30, 4: 30, 5: 40, 14: 100}
COMMANDS = {"raids": "run", "ranked": "ranked", "restore": "restore"}
PATTERNS = [
    (r"\S+ opponent #(\d+) \| \d+ wins", lambda s, m: s.update(rival=int(m[1]))),
    (r"\S+ beat #\d+ \| (\d+) wins", lambda s, m: s.update(wins=int(m[1]))),
    (r"\S+ (\S+) \| (\d+) (rewards|wins)", lambda s, m: s.update(step=m[1], **{m[3]: int(m[2])})),
    (r"Verified map (\d+): (\d+)/(\d+)", lambda s, m: (s.update(map=[int(m[1]), f"{m[2]}/{m[3]}"]), s["sizes"].update({m[1]: int(m[3])}))),
    (r"Offline reset to (\S+)", lambda s, m: s.update(date=m[1])),
    (r"Phone date restored; Airplane Mode off|Stopped; phone date is restored", lambda s, m: s.update(date="Real date")),
    (r"Picking (\S+) of .*", lambda s, m: s.update(pick=m[1])),
    (r"(?:Stopping|Error): (.+)", lambda s, m: s.update(error=m[1])),
]


def parse(state: dict, line: str) -> None:
    """Fold one line of helper output into the panel state."""
    state["log"] = (state["log"] + [line])[-40:]
    for pattern, apply in PATTERNS:
        if match := re.fullmatch(pattern, line):
            apply(state, match)
            return


def size(number: int, sizes: dict[int, int]) -> float:
    """A map's chest points, interpolated from the nearest known maps when it has not been seen."""
    if number in sizes:
        return sizes[number]
    below = max((n for n in sizes if n < number), default=None)
    above = min((n for n in sizes if n > number), default=None)
    if below is None or above is None:
        return sizes[below if above is None else above]
    return sizes[below] + (sizes[above] - sizes[below]) * (number - below) / (above - below)


def estimate(state: dict, seconds: float) -> float | None:
    """Seconds until prestige at this run's average pace, each chest is 5 points."""
    if not state["map"] or state["rewards"] < 2 or seconds <= 0:
        return None
    number, (points, total) = state["map"][0], map(int, state["map"][1].split("/"))
    sizes = {**KNOWN_SIZES, **{int(k): v for k, v in state["sizes"].items()}}
    per_point = seconds / state["rewards"] / 5
    return (total - points + sum(size(n, sizes) for n in range(number + 1, 15))) * per_point


def thumbnail(path: Path) -> str | None:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        return None
    image = cv2.resize(image, (240, round(240 * image.shape[0] / image.shape[1])), interpolation=cv2.INTER_AREA)
    ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return "data:image/jpeg;base64," + base64.b64encode(jpeg.tobytes()).decode() if ok else None


class Panel:
    """Methods without an underscore are callable from the page."""

    def __init__(self):
        self._process = None
        self._lines = queue.Queue()
        self._state = {"running": False, "mode": "raids", "step": "", "rewards": 0, "wins": 0, "rival": None,
                       "map": None, "date": None, "pick": None, "error": None, "log": [], "screen": None, "eta": None,
                       "sizes": json.loads(SIZES.read_text()) if SIZES.exists() else {}}
        self._started = time.time()
        self._shown = time.time()
        self._window = None

    def start(self, mode):
        if mode not in COMMANDS or self._running():
            return
        self._state.update(running=True, mode=mode, step="starting", rewards=0, wins=0, rival=None, map=None,
                           pick=None, error=None, log=[])
        self._shown = self._started = time.time()
        self._process = subprocess.Popen([sys.executable, "-u", str(ROOT / "launch.py"), COMMANDS[mode]], cwd=ROOT,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        threading.Thread(target=self._read, args=(self._process,), daemon=True).start()
        self._render()

    def stop(self):
        if self._running():
            self._process.send_signal(signal.SIGTERM)
            self._state["step"] = "stopping"
            self._render()

    def _running(self):
        return self._process is not None and self._process.poll() is None

    def _read(self, process):
        for line in process.stdout:
            self._lines.put(line.rstrip())
        process.wait()
        self._lines.put(None)

    def _closing(self):
        # the helper must finish restoring the phone before the window can go
        if self._running():
            self.stop()
            return False
        return True

    def _render(self):
        self._state["eta"] = estimate(self._state, time.time() - self._started) if self._state["running"] else None
        if self._window is not None:
            self._window.evaluate_js(f"render({json.dumps(self._state)})")
        self._state["screen"] = None

    def _pump(self):
        self._render()
        while True:
            try:
                line = self._lines.get(timeout=1)
            except queue.Empty:
                line = ""
            if line is None:
                self._state.update(running=False, step="" if self._state["error"] else "done")
            elif line:
                parse(self._state, line)
                if line.startswith("Verified map"):
                    SIZES.write_text(json.dumps(self._state["sizes"]))
            # the helper saves a capture whenever its next move changes
            captures = list((ROOT / "captures").glob("*.png"))
            newest = max(captures, key=lambda p: p.stat().st_mtime, default=None)
            if newest is not None and newest.stat().st_mtime > self._shown:
                self._shown = newest.stat().st_mtime
                self._state["screen"] = thumbnail(newest)
            if line != "" or self._state["screen"]:
                self._render()

    def run(self):
        import webview

        self._window = webview.create_window("Path of Kings", html=(ROOT / "panel.html").read_text(), width=360,
                                             height=780, resizable=False, background_color="#241913", js_api=self)
        self._window.events.closing += self._closing
        webview.start(self._pump)
