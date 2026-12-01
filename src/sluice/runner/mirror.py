"""Mirror a hand-started run's log lines into the container's log.

`docker exec sluice sluice run` writes to the terminal that started it, not to the
container's log, so the log store would never see a run started by hand. When a command
runs in a process whose standard output is not the container's main process's, its log
lines are written to both.
"""

from __future__ import annotations

import os
import sys
from typing import TextIO

# The standard output of the container's main process (PID 1): what `docker logs`, and so
# the log shipper, reads.
MAIN_STDOUT = "/proc/1/fd/1"


class Tee:
    """A write-only text stream that writes to several streams."""

    def __init__(self, *streams: TextIO) -> None:
        self._streams = streams

    def write(self, text: str) -> int:
        for stream in self._streams:
            try:
                stream.write(text)
            except OSError, ValueError:
                pass  # one stream going away must not stop the run or the other stream
        return len(text)

    def flush(self) -> None:
        for stream in self._streams:
            try:
                stream.flush()
            except OSError, ValueError:
                pass


# @spec RUNNER-LOG-010, RUNNER-LOG-011
def container_log(main_stdout: str = MAIN_STDOUT, own: TextIO | None = None) -> TextIO | None:
    """The container's log, opened for appending, or ``None`` when there is nothing to mirror to.

    ``None`` when this process's standard output already is the main process's (the
    scheduler and the runs it starts), and when the main process's standard output does
    not exist or cannot be opened (outside a container, for example).
    """
    own = own if own is not None else sys.stdout
    try:
        main, mine = os.stat(main_stdout), os.fstat(own.fileno())
        if (main.st_dev, main.st_ino) == (mine.st_dev, mine.st_ino):
            return None
        return open(main_stdout, "a", buffering=1)  # noqa: SIM115 - held for the process's life
    except OSError, ValueError, AttributeError:
        return None


# @spec RUNNER-LOG-010
def log_stream(main_stdout: str = MAIN_STDOUT) -> TextIO | None:
    """Where to log: ``None`` for standard output alone, or a tee that adds the container's log."""
    mirror = container_log(main_stdout)
    return Tee(sys.stdout, mirror) if mirror is not None else None  # type: ignore[return-value]
