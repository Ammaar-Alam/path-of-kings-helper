"""Build Path of Kings.app, a launcher that opens the control panel from this checkout."""

import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).parent
APP = ROOT / "dist" / "Path of Kings.app"

# the panel's pixel crown on a 22 x 15 grid, colors are the panel's tokens in sRGB
CROWN = [
    ("#1a0f0b", [(1, 3), (4, 3), (4, 5), (6, 5), (6, 7), (7, 7), (7, 4), (9, 4), (9, 1), (13, 1), (13, 4), (15, 4), (15, 7),
                 (16, 7), (16, 5), (18, 5), (18, 3), (21, 3), (21, 15), (1, 15)]),
    ("#f2c14e", [(2, 4), (3, 4), (3, 6), (5, 6), (5, 8), (8, 8), (8, 5), (10, 5), (10, 2), (12, 2), (12, 5), (14, 5), (14, 8),
                 (17, 8), (17, 6), (19, 6), (19, 4), (20, 4), (20, 14), (2, 14)]),
    ("#b7832a", [(2, 11), (20, 11), (20, 14), (2, 14)]),
    ("#d13a3b", [(10, 8), (12, 8), (12, 10), (10, 10)]),
    ("#fbefc0", [(3, 4), (4, 4), (4, 5), (3, 5)]),
    ("#fbefc0", [(10, 2), (11, 2), (11, 3), (10, 3)]),
]


def bgr(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (5, 3, 1))


def icon(size: int = 1024) -> np.ndarray:
    image = np.zeros((size, size, 4), np.uint8)
    inset, radius = size // 10, size // 5
    plate = np.zeros((size, size), np.uint8)
    cv2.rectangle(plate, (inset + radius, inset), (size - inset - radius, size - inset), 255, -1)
    cv2.rectangle(plate, (inset, inset + radius), (size - inset, size - inset - radius), 255, -1)
    for x in (inset + radius, size - inset - radius):
        for y in (inset + radius, size - inset - radius):
            cv2.circle(plate, (x, y), radius, 255, -1, cv2.LINE_AA)
    image[..., :3] = bgr("#251a15")
    # planks, as on the panel background
    for y in range(inset + size // 9, size - inset, size // 9):
        image[y:y + size // 120, :, :3] = bgr("#1d1410")
    image[..., 3] = plate
    scale, left, top = size * 30 // 1024, size // 2 - 11 * size * 30 // 1024, size // 2 - 8 * size * 30 // 1024
    for color, points in CROWN:
        polygon = np.array([(left + x * scale, top + y * scale) for x, y in points], np.int32)
        cv2.fillPoly(image, [polygon], (*bgr(color), 255))
    image[..., 3] = np.minimum(image[..., 3], plate)
    return image


def main() -> None:
    shutil.rmtree(APP, ignore_errors=True)
    (APP / "Contents" / "MacOS").mkdir(parents=True)
    (APP / "Contents" / "Resources").mkdir()
    with (APP / "Contents" / "Info.plist").open("wb") as stream:
        plistlib.dump({
            "CFBundleName": "Path of Kings", "CFBundleDisplayName": "Path of Kings", "CFBundleIdentifier": "com.ammaaralam.pathofkings",
            "CFBundleExecutable": "path-of-kings", "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "1.0.0", "CFBundleVersion": "1", "LSMinimumSystemVersion": "13.0",
        }, stream)
    launcher = APP / "Contents" / "MacOS" / "path-of-kings"
    # Finder starts apps with a bare PATH, Homebrew's node and the checkout live outside it
    launcher.write_text(f'''#!/bin/bash
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
checkout={str(ROOT)!r}
if [ ! -x "$checkout/run.sh" ]; then
  osascript -e 'display alert "Path of Kings" message "The helper folder was not found at {ROOT}. Rebuild the app from your checkout with build_app.py."'
  exit 1
fi
exec "$checkout/run.sh" ui
''')
    launcher.chmod(0o755)
    with tempfile.TemporaryDirectory() as temporary:
        iconset = Path(temporary) / "icon.iconset"
        iconset.mkdir()
        full = icon()
        for size in (16, 32, 128, 256, 512):
            for factor, suffix in ((1, ""), (2, "@2x")):
                pixels = cv2.resize(full, (size * factor, size * factor), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(iconset / f"icon_{size}x{size}{suffix}.png"), pixels)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(APP / "Contents" / "Resources" / "icon.icns")], check=True)
    archive = ROOT / "dist" / "Path-of-Kings.zip"
    archive.unlink(missing_ok=True)
    subprocess.run(["ditto", "-c", "-k", "--norsrc", "--keepParent", str(APP), str(archive)], check=True)
    print(f"Built {APP}\nArchive {archive}")


if __name__ == "__main__":
    main()
