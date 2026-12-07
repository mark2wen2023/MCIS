# Reproduce the independent A13 evaluator

The adjacent tar.xz is the byte-identical archive of the actual baseline and revised scoring code, custody entry, patch, synthetic smoke fixtures, regression tests, and independent regression log. It contains no real-vessel drawings, models or withheld truth. The original evaluator is retained to reproduce false-pass regressions. The archive is not a Skill installer or a release certificate.

```sh
sha256sum -c ARCHIVE_SHA256SUMS
tar -xJf Chat-A13-Independent-QA-20261208.tar.xz
cd a13
python -m pytest -q revision/test_score_a13.py revision/test_hardening.py revision/test_custody.py
```

Expected result from this checkpoint: 45 passed. Python pytest is required. Use the scorer and custody wrapper inside `a13/revision/` together; the separately browsable custody wrapper is provided for review only. Do not change the original scoring thresholds. Real blind testing requires independent verification of every output manifest file, independently authenticated and complete output census, source drawing identity, frozen denominators and reference truth, and actual process isolation. The wrapper currently binds candidate 7061f8be8e0e7e2282c4eb3e75204525ffca3f0e; later candidates need their own frozen evaluator binding and validation. No final release decision is asserted.
