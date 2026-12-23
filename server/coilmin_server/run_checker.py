"""Child process: hand the certificate on stdin to the independent checker whose path is the argument.

Started with `python -I`, so nothing but the standard library and that one file can be imported.
"""

import importlib.util
import json
import sys


def main() -> None:
    spec = importlib.util.spec_from_file_location("coilmin_check", sys.argv[1])
    assert spec and spec.loader
    checker = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = checker  # dataclasses look their module up there
    spec.loader.exec_module(checker)
    report = checker.check(json.loads(sys.stdin.buffer.read()))
    json.dump({"valid": report["valid"], "problems": report["problems"][:5]}, sys.stdout)


if __name__ == "__main__":
    main()
