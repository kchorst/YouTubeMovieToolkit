"""Cooperative cancellation and a total budget between YouTube API calls."""
from __future__ import annotations

from dataclasses import dataclass
from time import monotonic, sleep


def http_status(exception):
    try:
        return int(exception.resp.status)
    except (AttributeError, TypeError, ValueError):
        return None


def mutation_may_have_succeeded(exception):
    """A rejected 4xx has an outcome; transport and server errors may not."""
    status = http_status(exception)
    if status is not None:
        return status == 408 or status >= 500
    return isinstance(exception, OSError)


@dataclass(frozen=True)
class RequestBudget:
    deadline: float
    cancel_event: object = None

    @classmethod
    def start(cls, seconds, cancel_event=None):
        return cls(monotonic() + seconds, cancel_event)

    def check(self):
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise InterruptedError("Stopped before the next YouTube request.")
        if monotonic() >= self.deadline:
            raise TimeoutError("The YouTube operation reached its time limit.")

    def remaining(self):
        self.check()
        return self.deadline - monotonic()

    def read(self, request, *, attempts=1):
        """Retry explicitly transient reads only, and honor Stop during backoff."""
        for attempt in range(attempts):
            self.check()
            try:
                response = request.execute()
            except Exception as exc:
                transient = (
                    http_status(exc) in {429, 500, 502, 503, 504}
                    or isinstance(exc, TimeoutError)
                )
                if not transient or attempt + 1 == attempts:
                    raise
                delay = min(.25 * (2 ** attempt), max(0, self.deadline - monotonic()))
                if self.cancel_event is not None:
                    self.cancel_event.wait(delay)
                else:
                    sleep(delay)
            else:
                self.check()
                return response

    def mutate(self, request):
        """Never retry writes. Return acknowledged responses, even after Stop."""
        self.check()
        return request.execute()


class IndeterminateYouTubeUpdate(RuntimeError):
    """A write may have reached YouTube before the client lost its response."""
