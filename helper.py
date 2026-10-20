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
    if height > 1600:
        pixels = cv2.resize(pixels, (round(width * 1600 / height), 1600), interpolation=cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", pixels)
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
