"""Wake the video worker on committed frames, with periodic crash recovery."""
import threading
import time

# A process starts with no idle observation. On restart it examines durable
# jobs immediately. The sweep also recovers writes committed by other processes.
IDLE_SWEEP_SECONDS = 15 * 60
frames_changed = threading.Event()


class Schedule:
    def __init__(self):
        self.sweep_at = 0

    def check(self, connect):
        import video_ocr

        if not frames_changed.is_set() and time.monotonic() < self.sweep_at:
            return 'idle-no-sql'
        # Clear before scanning so a concurrent commit can wake the next pass.
        frames_changed.clear()
        self.sweep_at = 0
        status = video_ocr.tick(connect)
        if status == 'idle':
            self.sweep_at = time.monotonic() + IDLE_SWEEP_SECONDS
        return status
