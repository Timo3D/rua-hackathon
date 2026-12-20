"""Opt-in local preview for the Spectre's OV08X40 on Intel IPU6."""

import os
import select
import subprocess
import threading
from contextlib import closing
from pathlib import Path

import cv2
import numpy as np

ROOT = Path.home() / ".local/opt/rua-camera"
CAM = ROOT / "local/bin/cam"
SENSOR = r"\_SB_.PC00.LNK0"
WIDTH, HEIGHT, STRIDE = 1928, 1208, 1952  # Unpacked 10-bit GRBG, padded rows
CAMERA_LOCK = threading.Lock()


def available():
    if not os.access(CAM, os.X_OK):
        return False
    for name in Path("/sys/class/video4linux").glob("v4l-subdev*/name"):
        try:
            if name.read_text().startswith("ov08x40 "):
                return True
        except OSError:
            continue
    return False


def jpeg(raw):
    # Average each 2x2 Bayer cell, skipping the line padding. The sensor's
    # black level is 64 in 10 bits. Estimate channel gains on a small sample.
    pixels = np.frombuffer(raw, dtype="<u2").reshape(HEIGHT, STRIDE)[:, :WIDTH]
    green = cv2.addWeighted(pixels[::2, ::2], 0.5, pixels[1::2, 1::2], 0.5, 0)
    bgr = cv2.merge((pixels[1::2, ::2], green, pixels[::2, 1::2]))
    sample = np.maximum(bgr[::8, ::8].astype(np.float32) - 64, 0)
    means = sample.mean(axis=(0, 1))
    gain = np.clip(means[1] / np.maximum(means, 1), 0.5, 3)
    white = max(32, np.percentile(sample * gain, 99.5))
    linear = np.maximum((bgr.astype(np.float32) - 64) * (gain / white), 0)
    display = (np.sqrt(np.minimum(linear, 1)) * 255).astype(np.uint8)
    ok, data = cv2.imencode(".jpg", display, [cv2.IMWRITE_JPEG_QUALITY, 80])
    if not ok:
        raise OSError("JPEG encoding failed")
    return data.tobytes()


def frames():
    # cam writes only to an anonymous pipe. Keep its diagnostics separate
    # and pass no simulator environment variables or API credentials.
    libs = "lib/x86_64-linux-gnu"
    env = {"LD_LIBRARY_PATH": f"{ROOT / 'local' / libs}:{ROOT / 'deps/usr' / libs}"}
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb", buffering=0) as source:
        with os.fdopen(write_fd, "wb") as sink:
            proc = subprocess.Popen(
                [
                    str(CAM),
                    "-c",
                    SENSOR,
                    "-C",
                    f"--stream=role=raw,width={WIDTH},height={HEIGHT},pixelformat=SGRBG10",
                    f"--file=/dev/fd/{sink.fileno()}",
                ],
                pass_fds=(sink.fileno(),),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        try:
            raw = bytearray(HEIGHT * STRIDE * 2)
            while True:
                remaining = memoryview(raw)
                while remaining:
                    if not select.select([source], [], [], 4)[0]:
                        raise TimeoutError("Camera stalled")
                    count = source.readinto(remaining)
                    if not count:
                        raise OSError("Camera stopped")
                    remaining = remaining[count:]
                yield jpeg(raw)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def preview(handler):
    if not available():
        return handler.send_error(503)
    if not CAMERA_LOCK.acquire(blocking=False):
        return handler.send_error(409)
    started = False
    try:
        with closing(frames()) as feed:
            handler.connection.settimeout(3)
            for frame in feed:
                if not started:
                    handler.send_response(200)
                    handler.send_header("Content-Type", "application/octet-stream")
                    handler.send_header("Cache-Control", "no-store")
                    handler.send_header("Cross-Origin-Resource-Policy", "same-origin")
                    handler.end_headers()
                    started = True
                handler.wfile.write(len(frame).to_bytes(4, "big") + frame)
    except OSError:
        if not started:
            handler.send_error(503)
    finally:
        CAMERA_LOCK.release()
