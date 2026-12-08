"""Run a file of zero-argument assertion tests without adding a runtime dependency."""
import argparse
import importlib.util
import inspect
import time
from pathlib import Path


def run(path: Path):
    path = path.resolve(strict=True)
    spec = importlib.util.spec_from_file_location("skill_assertion_tests", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tests = sorted((name, value) for name, value in vars(module).items()
                   if name.startswith("test_") and callable(value))
    if not tests:
        raise ValueError("未发现 test_* 函数")
    failed = []
    start = time.monotonic()
    for name, fn in tests:
        if inspect.signature(fn).parameters:
            failed.append((name, "runner only accepts zero-argument tests"))
            print(f"{name} ... ERROR (参数测试函数不支持)")
            continue
        try:
            fn()
            print(f"{name} ... ok")
        except Exception as exc:
            failed.append((name, f"{type(exc).__name__}: {exc}"))
            print(f"{name} ... FAIL ({type(exc).__name__}: {exc})")
    print(f"Ran {len(tests)} tests in {time.monotonic() - start:.3f}s")
    print("OK" if not failed else f"FAILED ({len(failed)})")
    return 0 if not failed else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("test_file", type=Path)
    raise SystemExit(run(parser.parse_args().test_file))
