"""Own the controller lock and USB transport for the full run."""

import argparse
import errno
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
import traceback
from urllib.request import urlopen

import clock
from phone import Phone
from runner import climb, run

ROOT = Path(__file__).parent


def check_port(port=8100):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
            raise RuntimeError(f"Port {port} is already in use by another running process") from None


def main():
    parser = argparse.ArgumentParser(description="Path of Kings raids and ranked climbs over USB")
    parser.add_argument("mode", choices=("run", "ranked", "inspect", "restore", "stop", "ui"), nargs="?", default="run")
    parser.add_argument("--raids", type=int, help="Stop after this many verified chest rewards")
    args = parser.parse_args()
    if args.raids is not None and args.raids < 1:
        parser.error("--raids must be positive")
    os.chdir(ROOT)
    if args.mode == "ui":
        # the window starts each run as its own helper process, which takes the lock
        from panel import Panel

        Panel().run()
        return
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
            if clock.STATE.exists() and clock.read_state().get("dirty"):
                raise RuntimeError("No helper is running, but the phone clock still needs recovery; keep it offline and run ./run.sh restore")
            print("No helper is running")
            return
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()))
        lock.flush()
        if args.mode in ("run", "ranked") and clock.STATE.exists():
            # a manual start means the phone clock was already set right, only this run's date changes need undoing
            clock.write_state({**clock.read_state(), "dirty": False})
        check_port()
        node = Path("/opt/homebrew/opt/node@22/bin")
        if node.exists():
            os.environ["PATH"] = str(node) + os.pathsep + os.environ["PATH"]
        config = json.loads((ROOT / ".usb" / "config.json").read_text())
        children = []
        phone = None
        restore_on_exit = False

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
            runner = spawn(["xcodebuild", "test-without-building", *common, "-only-testing:WebDriverAgentRunner/UITestingUITests/testRunner"], "runner.log")
            bridge = spawn(["node", "usb.cjs", config["udid"]], "bridge.log")

            def check_transport():
                if bridge.poll() is not None:
                    raise RuntimeError("USB bridge exited; inspect .usb/bridge.log")
                if runner.poll() is not None:
                    log = (ROOT / ".usb" / "runner.log").read_text(errors="replace")
                    failure = log.rsplit("Testing failed:", 1)[-1]
                    if "Developer App Certificate is not trusted" in failure:
                        raise RuntimeError("iOS rejected the runner certificate. Verify the phone has the real date before reconnecting Wi-Fi, then unlock it and retry ./run.sh online for certificate validation")
                    if "connection was invalidated" in failure:
                        raise RuntimeError("Xcode lost its connection to the iPhone automation runner; inspect .usb/runner.log")
                    raise RuntimeError("iPhone automation runner exited; inspect .usb/runner.log")

            deadline = time.monotonic() + 60
            while True:
                check_transport()
                try:
                    with urlopen("http://127.0.0.1:8100/status", timeout=2) as response:
                        if json.load(response)["value"].get("ready"):
                            break
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise RuntimeError("USB runner did not become ready")
                time.sleep(.5)
            phone = Phone(check_transport)
            if args.mode == "inspect":
                frame = phone.frame()
                frame.save("inspect")
                print("\n".join(f"{w.x:.3f} {w.y:.3f} {w.value}" for w in frame.words))
            elif args.mode == "restore":
                clock.write_state({"dirty": True})
                restore_on_exit = True
            elif args.mode == "ranked":
                climb(phone)
                restore_on_exit = True
            else:
                run(phone, args.raids)
                restore_on_exit = True
        except KeyboardInterrupt:
            print("Stopping", flush=True)
            restore_on_exit = args.mode != "inspect"
        except (RuntimeError, OSError) as error:
            print(f"Stopping: {error}", flush=True)
            # iOS will not relaunch the runner offline with a future date, so a phone left there blocks the next run
            restore_on_exit = args.mode != "inspect" and phone is not None and all(c.poll() is None for c in children)
            if not restore_on_exit and clock.STATE.exists() and clock.read_state().get("dirty"):
                print("Phone settings left in place; restore the real date before going online", flush=True)
            raise
        finally:
            try:
                if phone is not None and restore_on_exit and clock.STATE.exists() and clock.read_state().get("dirty"):
                    print("Restoring the real phone date before reconnecting; press Ctrl-C again to cancel cleanup", flush=True)
                    try:
                        clock.restore(phone)
                    except KeyboardInterrupt:
                        print("Clock cleanup cancelled; use ./run.sh restore before going online", flush=True)
                        raise SystemExit(130)
                    except Exception as error:
                        raise RuntimeError("Phone clock restoration failed. Keep the phone offline, reconnect USB, and run ./run.sh restore before reconnecting multiplayer") from error
                    print("Phone date restored; Airplane Mode off", flush=True)
            finally:
                signal.signal(signal.SIGTERM, signal.SIG_IGN)
                signal.signal(signal.SIGINT, signal.SIG_IGN)
                for process in reversed(children):
                    if process.poll() is None:
                        try:
                            os.killpg(process.pid, signal.SIGTERM)
                            try:
                                process.wait(timeout=1)
                            except subprocess.TimeoutExpired:
                                os.killpg(process.pid, signal.SIGKILL)
                                process.wait()
                        except ProcessLookupError:
                            process.wait()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as error:
        with (ROOT / ".usb" / "error.log").open("w") as log:
            traceback.print_exc(file=log)
        print(f"Error: {error}\nDetails: {ROOT / '.usb/error.log'}", file=sys.stderr)
        sys.exit(1)
