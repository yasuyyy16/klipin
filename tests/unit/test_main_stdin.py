"""FFmpeg yang membaca keyboard berhenti saat "q" ditekan di terminal Klipin, jadi videonya terpotong."""

import subprocess
import sys

CHILD = "import sys; print(repr(sys.stdin.read()))"
PARENT = ("import subprocess, sys; from klipin import __main__ as m; m.detach_stdin(); "
          f"print(subprocess.run([sys.executable, '-c', {CHILD!r}], capture_output=True, text=True).stdout)")


def test_child_processes_do_not_see_terminal_input():
    out = subprocess.run([sys.executable, "-c", PARENT], input="q", capture_output=True, text=True, timeout=60,
                         check=False)
    assert out.stdout.strip() == "''", out.stderr
