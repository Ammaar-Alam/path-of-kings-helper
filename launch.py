"""Own the controller lock and USB transport for the full run."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import time
from urllib.request import urlopen

import clock
from phone import Phone
from runner import run

ROOT = Path(__file__).parent


def main():
    parser = argparse.ArgumentParser(description="Offline Path of Kings raids over USB")
    parser.add_argument("mode", choices=("run", "inspect", "restore", "stop"), nargs="?", default="run")
    parser.add_argument("--raids", type=int, help="Stop after this many verified chest rewards")
    args = parser.parse_args()
    if args.raids is not None and args.raids < 1:
        parser.error("--raids must be positive")
    os.chdir(ROOT)
    with (ROOT / ".usb" / "run.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if args.mode != "stop":
                parser.error("Another helper is already running")
            lock.seek(0)
            os.kill(int(lock.read()), signal.SIGTERM)
            deadline = time.monotonic() + 120
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Helper has not finished stopping")
                    time.sleep(.25)
            if clock.STATE.exists() and clock.read_state().get("dirty"):
                raise RuntimeError("Helper stopped but clock restoration is still needed; run ./run.sh restore")
            print("Stopped; phone date is restored")
            return
        if args.mode == "stop":
            print("No helper is running")
            return
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()))
        lock.flush()
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", 8100))
            except OSError:
                raise RuntimeError("Port 8100 is already in use; stop the existing USB bridge first")
        node = Path("/opt/homebrew/opt/node@22/bin")
        if node.exists():
            os.environ["PATH"] = str(node) + os.pathsep + os.environ["PATH"]
        config = json.loads((ROOT / ".usb" / "config.json").read_text())
        children = []
        phone = None

        def spawn(command, log):
            with (ROOT / ".usb" / log).open("w") as output:
                process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
            children.append(process)
            return process

        def stop(signum, frame):
            raise KeyboardInterrupt

        signal.signal(signal.SIGTERM, stop)
        try:
            project = ".usb/node_modules/appium-webdriveragent/WebDriverAgent.xcodeproj"
            common = ["-project", project, "-scheme", "WebDriverAgentRunner", "-destination", "id=" + config["udid"], "-derivedDataPath", ".usb/build", "-quiet"]
            if not (ROOT / ".usb/build/Build/Products/Debug-iphoneos/WebDriverAgentRunner-Runner.app").exists():
                build = spawn(["xcodebuild", "build-for-testing", *common, "DEVELOPMENT_TEAM=" + config["team"], "CODE_SIGN_STYLE=Automatic", "-allowProvisioningUpdates", "-allowProvisioningDeviceRegistration"], "build.log")
                if build.wait() != 0:
                    raise RuntimeError("Runner build failed; inspect .usb/build.log")
            transport_start = len(children)
            spawn(["xcodebuild", "test-without-building", *common, "-only-testing:WebDriverAgentRunner/UITestingUITests/testRunner"], "runner.log")
            spawn(["node", "usb.cjs", config["udid"]], "bridge.log")
            deadline = time.monotonic() + 60
            while True:
                if any(p.poll() is not None for p in children[transport_start:]):
                    raise RuntimeError("USB transport exited; inspect .usb/runner.log and .usb/bridge.log")
                try:
                    with urlopen("http://127.0.0.1:8100/status", timeout=2) as response:
                        if json.load(response)["value"].get("ready"):
                            break
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("USB runner did not become ready")
                time.sleep(.5)
            phone = Phone()
            if args.mode == "inspect":
                frame = phone.frame()
                frame.save("inspect")
                print("\n".join(f"{w.x:.3f} {w.y:.3f} {w.value}" for w in frame.words))
            elif args.mode == "restore":
                clock.write_state({"dirty": True})
            else:
                if clock.STATE.exists() and clock.read_state().get("dirty"):
                    print("Recovering the phone clock from an interrupted run", flush=True)
                    clock.restore(phone)
                run(phone, args.raids)
        except KeyboardInterrupt:
            print("Stopping", flush=True)
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                if phone is not None and args.mode != "inspect":
                    clock.restore(phone)
                    print("Phone date restored; Airplane Mode off", flush=True)
            finally:
                for process in reversed(children):
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGTERM)
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            os.killpg(process.pid, signal.SIGKILL)


if __name__ == "__main__":
    main()
