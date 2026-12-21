#!/usr/bin/env python3
"""Command-line entry point for Dashcam Toolkit."""

import signal
import sys

from dashcam_core.app import main


def terminate(signum, frame):
    # Unwind file publication and export cleanup on a normal kill.
    raise SystemExit(128 + signum)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    sys.exit(main(launcher=__file__))
