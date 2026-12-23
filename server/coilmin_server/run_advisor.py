"""Child process: a batch on stdin, the coil width advice as JSON on stdout."""

import json
import sys

from coilmin.advisor import advise
from coilmin.worker import read_request


def main() -> None:
    request = json.loads(sys.stdin.buffer.read())
    json.dump(advise(read_request(request), request["step_mm"], workers=request["workers"]), sys.stdout)


if __name__ == "__main__":
    main()
