"""Local screen reading for Path of Kings."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Text:
    value: str
    x: float
    y: float


@dataclass
class Frame:
    image: object
    words: list[Text]

    def find(self, pattern: str, *, top: float = 0, bottom: float = 1) -> Text | None:
        # OCR often merges or splits words, so a space in a label also matches none
        pattern = pattern.replace(" ", r"\s*")
        return next((w for w in self.words if top <= w.y <= bottom and re.fullmatch(pattern, w.value, re.I)), None)

    def save(self, name: str) -> None:
        import cv2

        folder = Path(__file__).parent / "captures"
        folder.mkdir(exist_ok=True)
        if not cv2.imwrite(str(folder / f"{name}.png"), self.image):
            raise RuntimeError("Could not save the captured screen")
        (folder / f"{name}.json").write_text(json.dumps([vars(w) for w in self.words], indent=2))


def recognize(pixels: object) -> Frame:
    import cv2
    import Vision
    from Foundation import NSData

    height, width = pixels.shape[:2]
    small = pixels
    if height > 1600:
        small = cv2.resize(pixels, (round(width * 1600 / height), 1600), interpolation=cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", small)
    if not ok:
        raise RuntimeError("Could not encode the phone screen")
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(NSData.dataWithBytes_length_(png.tobytes(), len(png)), None)
    success, error = handler.performRequests_error_([request], None)
    if not success:
        raise RuntimeError(f"Text recognition failed: {error}")
    words = []
    for item in request.results() or []:
        box = item.boundingBox()
        words.append(Text(str(item.topCandidates_(1)[0].string()), box.origin.x + box.size.width / 2, 1 - box.origin.y - box.size.height / 2))
    return Frame(pixels, sorted(words, key=lambda w: w.y))


def power(frame: Frame, x: float) -> float | None:
    """Power of the hero card centered at x, read right of its fist icon on the full screenshot."""
    import cv2
    import numpy as np

    icon = cv2.imread(str(Path(__file__).with_name("power.png")), cv2.IMREAD_GRAYSCALE)
    height, width = frame.image.shape[:2]
    # icon was cut from a 1290 px wide screenshot
    icon = cv2.resize(icon, None, fx=width / 1290, fy=width / 1290)
    top, left = int(.5 * height), int((x - .14) * width)
    strip = cv2.cvtColor(frame.image[top:int(.57 * height), left:int(x * width)], cv2.COLOR_BGR2GRAY)
    # only the white fill and dark outline, the art behind the corners changes per hero
    mask = ((icon > 190) | (icon < 70)).astype(np.uint8) * 255
    _, _, _, (ix, iy) = cv2.minMaxLoc(cv2.matchTemplate(strip, icon, cv2.TM_CCORR_NORMED, mask=mask))
    pad = icon.shape[0] // 10
    crop = frame.image[top + iy - pad:top + iy + icon.shape[0] + pad, left + ix + icon.shape[1]:int((x + .14) * width)]
    text = "".join(w.value for w in recognize(crop).words).translate(str.maketrans(",МмКк", ".MMKK")).replace(" ", "")
    # every power shows decimals, a missing point means a misread
    if not (match := re.fullmatch(r"(\d{1,3}\.\d{1,2})([KMBT])\.?", text, re.I)):
        return None
    return float(match[1]) * 1000 ** ("KMBT".index(match[2].upper()) + 1)
