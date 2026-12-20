"""Change detection for the four colours in the simulated overview camera."""

import cv2
import numpy as np

# HSV ranges isolate the props from the blue floor and yellow robot.
BANDS = {
    "small_box": [((0, 125, 65), (9, 255, 255)), ((171, 125, 65), (179, 255, 255))],
    "long_box": [((52, 100, 55), (88, 255, 255))],
    "tape_roll": [((12, 36, 110), (26, 115, 255))],
    "t_piece": [((134, 85, 75), (165, 255, 255))],
}


def masks(jpeg):
    raw = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if raw is None or raw.shape[:2] != (480, 640):
        raise ValueError("Unexpected overview frame")
    hsv = cv2.cvtColor(raw, cv2.COLOR_BGR2HSV)
    result = {}
    for name, bands in BANDS.items():
        mask = np.zeros(hsv.shape[:2], np.uint8)
        for lo, hi in bands:
            mask |= cv2.inRange(hsv, lo, hi)
        result[name] = cv2.medianBlur(mask, 5)
    return result


def changes(previous, current):
    # A two-pixel tolerance absorbs JPEG edge noise and minor settling.
    moved = set()
    for name, before in previous.items():
        after = current[name]
        lost = cv2.subtract(before, cv2.dilate(after, None, iterations=2))
        gained = cv2.subtract(after, cv2.dilate(before, None, iterations=2))
        if cv2.countNonZero(lost | gained) > 80:
            moved.add(name)
    return moved


def sample(capture):
    frame = capture()
    return frame, masks(frame)


class CameraWatch:
    """Compare settled views on the simulation thread, capture on a worker."""

    def __init__(self, reference, submit):
        self.reference = masks(reference)
        self.submit = submit
        self.reset()

    def reset(self):
        self.baseline = self.reference
        self.resample()
        self.count = 0

    def resample(self):
        self.reading = None
        self.last = None
        self.next_frame = 0
        self.status = "Waiting for a steady view"

    def ready(self, now, vision, timers, delay):
        """Allow scheduling only on fresh, stable frames, never during identification."""
        if vision.paused and not vision.pending:
            return False
        if self.reading is None:
            if now >= self.next_frame:
                self.reading = self.submit()
                self.next_frame = now + 0.6
            return False
        if not self.reading.done():
            return False
        reading, self.reading = self.reading, None
        try:
            jpeg, current = reading.result()
        except (OSError, ValueError, cv2.error):
            vision.invalidate()
            vision.pause("Camera unavailable. Check the simulator and retry.")
            self.status = "Camera unavailable"
            return False
        self.count += 1
        previous, self.last = self.last, current
        if previous is None or changes(previous, current):
            self.status = "Waiting for a steady view"
            if previous is not None and vision.pending:
                vision.invalidate()
            return False
        self.status = "Watching the fixed camera"
        if vision.pending:
            if vision.kind != "detect":
                return True
            vision.poll([], False, {})
            if vision.pending or vision.paused:
                return False
            result = vision.result
            if any(getattr(result, n) == "unclear" for n in BANDS):
                vision.pause("Object unclear. Review the camera and retry.")
                return False
            moved = changes(self.baseline, current)
            for name in BANDS:
                if getattr(result, name) == "home":
                    timers.pop(name, None)
                elif name not in timers or name in moved:
                    timers[name] = (None, now + delay)
            self.baseline = current
            vision.message = "Objects identified. Monitoring returns."
            return False
        if vision.verify:
            # The arm's own movement is expected. Reuse the post-pick view
            # as the new change baseline instead of billing a second detection.
            self.baseline = current
            return True
        if changes(self.baseline, current):
            vision.start(
                "detect", "Identify all displaced objects. No pick requested.", jpeg
            )
            return False
        return True
