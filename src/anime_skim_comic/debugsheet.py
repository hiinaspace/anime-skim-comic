"""Debug contact sheet: one row per beat, one thumbnail per tile (plus repeats dimmed)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from .segment import Segmentation

TW, TH = 160, 90
LABEL_W = 230
MAX_TILES = 8


def _grab(cap: cv2.VideoCapture, t: float) -> np.ndarray:
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    if not ok:
        return np.zeros((TH, TW, 3), np.uint8)
    return cv2.resize(frame, (TW, TH), interpolation=cv2.INTER_AREA)


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


def contact_sheet(
    seg: Segmentation, video: Path, t0: float, t1: float, out: Path
) -> None:
    cap = cv2.VideoCapture(str(video))
    rows = []
    for i, b in enumerate(seg.beats):
        if b.end < t0 or b.start > t1:
            continue
        label = np.zeros((TH, LABEL_W, 3), np.uint8)
        text = [
            f"#{i} {b.kind} {_mmss(b.start)}-{_mmss(b.end)}",
            f"{len(b.shots)} shots {len(b.tiles)} tiles {len(b.lines)} lines",
        ]
        lines = [seg.events[k].text for k in b.lines][:2]
        text += [ln[:34] for ln in lines]
        for k, tx in enumerate(text):
            cv2.putText(
                label,
                tx,
                (4, 14 + 16 * k),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (255, 255, 255),
                1,
            )
        cells = [label]
        for t in b.tiles[:MAX_TILES]:
            img = _grab(cap, t.poster)
            cv2.putText(
                img,
                f"a{t.angle} x{len(t.shots)} {t.size}",
                (3, 12),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (0, 255, 255),
                1,
            )
            cv2.putText(
                img,
                _mmss(t.start),
                (3, TH - 4),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.38,
                (0, 255, 0),
                1,
            )
            cells.append(img)
        row = np.concatenate(cells, axis=1)
        pad = np.zeros((TH, LABEL_W + MAX_TILES * TW - row.shape[1], 3), np.uint8)
        rows.append(np.concatenate([row, pad], axis=1))
        rows.append(np.full((2, rows[-1].shape[1], 3), 90, np.uint8))
    cap.release()
    if rows:
        cv2.imwrite(str(out), np.concatenate(rows, axis=0))
