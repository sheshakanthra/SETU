import re
import threading
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

_PLATE_CLEAN_RE = re.compile(r"[^A-Z0-9]")

_recognizer = None
_recognizer_lock = threading.Lock()


def _get_recognizer():
    global _recognizer
    if _recognizer is None:
        with _recognizer_lock:
            if _recognizer is None:
                from fast_plate_ocr import LicensePlateRecognizer

                _recognizer = LicensePlateRecognizer("cct-xs-v1-global-model", device="cpu")
    return _recognizer


def plate_crop(frame: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
    """Approximate plate region: middle 60% of bbox width (plates are rarely at the
    far left/right edge of a vehicle) and bottom 25% of bbox height — tighter than a
    flat bottom-third, cuts out more background/road."""
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = bbox
    x1, x2 = max(0, min(x1, width)), max(0, min(x2, width))
    y1, y2 = max(0, min(y1, height)), max(0, min(y2, height))
    bbox_w, bbox_h = x2 - x1, y2 - y1

    px1 = x1 + int(bbox_w * 0.20)
    px2 = x1 + int(bbox_w * 0.80)
    py1 = y1 + int(bbox_h * 0.75)

    return frame[py1:y2, px1:px2]


def read_plate(crop: np.ndarray) -> tuple[str, float] | None:
    if crop.size == 0 or crop.shape[0] < 4 or crop.shape[1] < 8:
        return None
    recognizer = _get_recognizer()
    predictions = recognizer.run(crop, return_confidence=True)
    prediction = predictions[0]
    text = _PLATE_CLEAN_RE.sub("", prediction.plate.upper())
    if not text:
        return None
    conf = float(np.mean(prediction.char_probs)) if prediction.has_confidence else 0.0
    return text, conf


@dataclass
class TrackVote:
    """Accumulates OCR reads for one track across sampled frames and resolves
    them to a single plate reading via confidence-weighted majority vote."""

    track_id: int
    vehicle_class: str
    ts_first: datetime
    ts_last: datetime | None = None
    bbox: tuple[int, int, int, int] | None = None
    frames_seen: int = 0
    votes: dict[str, float] = field(default_factory=dict)
    best_crop: np.ndarray | None = None
    best_conf: float = -1.0

    def __post_init__(self):
        if self.ts_last is None:
            self.ts_last = self.ts_first

    def add_read(self, reading: tuple[str, float] | None, crop: np.ndarray, ts: datetime, bbox: tuple[int, int, int, int]) -> None:
        self.frames_seen += 1
        self.ts_last = ts
        self.bbox = bbox
        if reading is None:
            return
        text, conf = reading
        self.votes[text] = self.votes.get(text, 0.0) + conf
        if conf > self.best_conf:
            self.best_conf = conf
            self.best_crop = crop.copy()

    def leading_text(self) -> str | None:
        if not self.votes:
            return None
        return max(self.votes, key=self.votes.get)

    def finalize_vote(self) -> tuple[str | None, float]:
        if not self.votes:
            return None, 0.0
        best_text = max(self.votes, key=self.votes.get)
        conf = min(1.0, self.votes[best_text] / self.frames_seen)
        return best_text, conf
