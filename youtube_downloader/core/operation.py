from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, Lock


class OperationCancelled(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Operation cancelled by user")


class CancellationToken:
    """One cancellation request shared by a worker and its caller."""

    def __init__(self) -> None:
        self._requested = Event()
        self._gate = Lock()

    @property
    def cancelled(self) -> bool:
        return self._requested.is_set()

    def cancel(self) -> bool:
        with self._gate:
            if self.cancelled:
                return False
            self._requested.set()
            return True

    def check(self) -> None:
        if self.cancelled:
            raise OperationCancelled()

    @contextmanager
    def finalize(self) -> Iterator[None]:
        """Authorize one commit against cancellation without holding a lock during I/O.

        Entry is the decision point. A later cancellation stops subsequent work
        but does not undo this commit. A failed commit still propagates its error.
        """
        with self._gate:
            self.check()
        yield
