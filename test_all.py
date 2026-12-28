#!/usr/bin/env python3
"""Run every test that needs no Resolve, in parts at the same time.

Run: python3 test_all.py

It finds each test_*.py by itself. Only test_resolve.py is left out, because it drives the one Resolve.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEFT_OUT = {"test_all.py", "test_resolve.py"}
PARTS_PER_FILE = 3  # Each part compiles the Swift programs of its cases again, so more parts save little.
ONE_PART = {"test_build.py"}  # Each part would build the public app again.
AT_ONCE = max(1, (os.cpu_count() or 1) * 3 // 4)  # Leaves a quarter of the processor cores free.
LONGEST_PART = 300  # Seconds
COUNT = r"^Ran (\d+) tests? in "  # A part that ran to its end prints this.
# Cases that take many seconds. Each gets a part of its own, and these parts start first, so none of them ends last.
OWN_PART = {
    "test_page.PageTest.test_quit_during_a_creation_waits_until_the_timeline_is_finished",
    "test_update.UpdateTest.test_the_app_installs_the_next_version_and_refuses_a_wrong_signature",
}


def case_ids(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from case_ids(test)
        else:
            yield test.id()


def find_cases():
    """File name -> the IDs of its cases."""
    loader = unittest.TestLoader()
    files = sorted(path for path in ROOT.glob("test_*.py") if path.name not in LEFT_OUT)
    found = {path.name: list(case_ids(loader.loadTestsFromName(path.stem))) for path in files}
    if loader.errors:
        sys.exit("\n".join(loader.errors))
    return found


def split(found):
    """The parts to run. Each is a list of IDs."""
    missing = OWN_PART.difference(*found.values()) | ONE_PART.difference(found)
    if missing:
        sys.exit("OWN_PART or ONE_PART in test_all.py has names that do not exist: %s" % ", ".join(sorted(missing)))
    parts = [[case] for case in sorted(OWN_PART)]
    for name, cases in found.items():
        rest = [case for case in cases if case not in OWN_PART]
        count = 1 if name in ONE_PART else PARTS_PER_FILE
        parts += [rest[n::count] for n in range(count)]
    return [part for part in parts if part]


def run(part):
    """How many cases ran, whether all of them passed, and the output."""
    command = [sys.executable, "-m", "unittest", *part]
    try:
        done = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=LONGEST_PART)
    except subprocess.TimeoutExpired as error:
        return 0, False, "%s\nStopped after %d seconds." % ((error.output or b"").decode(errors="replace"), LONGEST_PART)
    output = done.stdout.decode(errors="replace")
    count = re.findall(COUNT, output, re.MULTILINE)
    return int(count[-1]) if count else 0, done.returncode == 0, output


def report(failed):
    """Name the cases that failed, and save the whole output of their parts."""
    with tempfile.NamedTemporaryFile("w", prefix="failed-tests-", suffix=".txt", delete=False) as file:
        for part, output in failed:
            file.write("FAILED PART: %s\n%s\n" % (" ".join(part), output))
            if re.search(COUNT, output, re.MULTILINE):
                print("\n".join(re.findall(r"^(?:FAIL|ERROR): .+", output, re.MULTILINE)))
            else:  # The part was stopped or crashed, so it does not say which case failed.
                print("FAILED PART: %s\n%s" % (" ".join(part), output.strip()[-300:]))
    print("The output of the failed parts is in %s" % file.name)


def main():
    started = time.monotonic()
    found = find_cases()
    parts = split(found)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = list(pool.map(run, parts))

    failed = [(part, output) for part, (_, passed, output) in zip(parts, results) if not passed]
    for name, cases in found.items():
        print("%s: %d cases" % (name, len(cases)))
    ran, expected = sum(count for count, _, _ in results), sum(map(len, found.values()))
    print("Ran %d of %d cases in %.1f seconds. %d of %d parts failed." % (ran, expected, time.monotonic() - started, len(failed), len(parts)))
    if ran != expected:
        print("The number of cases that ran is wrong.")
    if failed:
        report(failed)
    sys.exit(1 if failed or ran != expected or not expected else 0)


if __name__ == "__main__":
    main()
