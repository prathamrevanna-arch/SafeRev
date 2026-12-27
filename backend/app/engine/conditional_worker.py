"""Isolate a single preview so its caller can stop native operations."""

import sys

from .conditional import Preview, Report, run

if __name__ == "__main__":
    request = Preview.model_validate_json(sys.stdin.buffer.read())
    sys.stdout.buffer.write(
        Report.model_validate(run(request)).model_dump_json().encode()
    )
