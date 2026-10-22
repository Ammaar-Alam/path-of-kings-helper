# Path of Kings Helper

Runs offline PvP raids or the ranked climb on a USB-connected iPhone. The Mac reads the screen locally and sends touches through WebDriverAgent; iPhone Mirroring is not required.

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

### Ranked

```bash
./run.sh ranked
```

Opens the Rank tab and spends 30 energy to climb. At each hero pick it reads the power of the three offered heroes and takes the strongest, then lets the fight play out, collects the reward, discards gear, and continues up the ladder. It stops after beating #1. When energy drops below 30 it advances the phone date offline the same way raids do, then climbs again.

### Control panel

```bash
./run.sh ui
```

Opens a window to start Raids or Ranked, stop safely, or restore the real date. It shows the current step, progress, the latest phone screen, and the helper's log. Closing the window during a run stops the helper first.

The window shows how long the run has been going and, once a few chests have landed, roughly how long until prestige at the current pace.

To open it from the Dock or Finder instead, build the app once from this folder:

```bash
.venv/bin/python build_app.py
```

This creates `dist/Path of Kings.app`, which opens the window from this checkout. Rebuild it if the folder moves.

## Stop

In another terminal:

```bash
./run.sh stop
```

Ctrl-C stops a foreground run. If a date reset was attempted, cleanup reads the phone's current date, corrects it if needed, and then turns Airplane Mode off. Press Ctrl-C again to cancel that cleanup and exit promptly. Runs that never changed the clock stop without opening Settings.

When clock restoration is needed, wait for `Phone date restored; Airplane Mode off` in the running terminal, or `Stopped; phone date is restored` from the stop command, before disconnecting USB. Do not close the running Terminal window to stop the helper.

If a run fails while the phone is still connected, it restores the real date and turns Airplane Mode off before exiting, like a normal stop. If the connection itself was lost or cleanup is cancelled, the phone is left offline with a future date and iOS will not relaunch the runner until the real date is back. Turn Set Automatically on under Settings > General > Date & Time, or run:

```bash
./run.sh restore
```

A manual start assumes the phone clock is already correct. Every day advance reads the date currently displayed on the phone and adds one day. Never reconnect multiplayer with a future phone date.

## Inspect and validate

```bash
./run.sh inspect
./run.sh run --raids 1
.venv/bin/python -m unittest -v
```

Screenshots and recognized labels are saved locally in `captures/`. Runtime logs and device configuration are under `.usb/`.

When map 14 is complete it prestiges and continues from the first map. Unknown screens stop the helper. Clan behavior after reconnection remains unverified.

## Requirements

macOS, Xcode, Python 3.11+, Node.js 22.12+ or another version supported by the pinned Appium packages, and a paired iPhone with Developer Mode enabled. The signed runner may need an initial online launch for iOS certificate validation while the phone has its real date.
