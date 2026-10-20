# Path of Kings Helper

Runs offline PvP raids on a USB-connected iPhone. The Mac reads the screen locally and sends touches through WebDriverAgent; iPhone Mirroring is not required.

## Run

The paired device, signing team, dependencies, and signed runner are configured locally under `.usb/`. These files are excluded from Git; a fresh clone needs device setup before it can run.

Connect the paired iPhone by USB, unlock it, and keep the Mac awake. iPhone Mirroring can stay closed. From this directory, run:

```bash
./run.sh
```

Keep the iPhone connected with a data cable. The helper uses available chests first, selects free team powerups, chooses Spare for coins, collects rewards, and waits through the league animation before starting another raid. Three-card events with a Tap to select prompt use the leftmost option, regardless of its wording.

Leave that Terminal window open; it can be minimized while the Mac is used for other work. The phone is occupied by the game during the run.

It reads the chest cooldown screen instead of assuming a fixed number of raids. Once the available chests are exhausted and map progress is readable, it verifies Airplane Mode is on and Wi-Fi is off, force-closes the game, advances the phone date by one day, and relaunches the game offline. Map progress is checked after each reward.

Unknown choices and payment prompts stop the run. Gear offers are discarded using the free left option. Ads and purchases are not selected. Game speed is unchanged.

## Stop

In another terminal:

```bash
./run.sh stop
```

Ctrl-C also stops a foreground run. If a date reset was attempted, cleanup closes the game, toggles automatic time on and off, verifies the real date, and then turns Airplane Mode off. The USB transport remains active until cleanup finishes. Runs that never changed the clock stop without opening Settings.

When clock restoration is needed, wait for `Phone date restored; Airplane Mode off` in the running terminal, or `Stopped; phone date is restored` from the stop command, before disconnecting USB. Do not close the running Terminal window to stop the helper.

If the cable disconnects or the process is forcibly killed, keep the phone offline, reconnect the cable, and restore it with:

```bash
./run.sh restore
```

The clock journal is saved atomically. An interrupted run is recovered before the next run starts. Never reconnect multiplayer with a future phone date.

## Inspect and validate

```bash
./run.sh inspect
./run.sh run --raids 1
.venv/bin/python -m unittest -v
```

Screenshots and recognized labels are saved locally in `captures/`. Runtime logs and device configuration are under `.usb/`.

The helper stops at unknown screens or completed map 14; it does not automatically prestige. Full progression through every map and clan behavior after reconnection remain unverified.

## Requirements

macOS, Xcode, Python 3.11+, Node.js 22.12+ or another version supported by the pinned Appium packages, and a paired iPhone with Developer Mode enabled. The signed runner may need an initial online launch for iOS certificate validation while the phone has its real date.
