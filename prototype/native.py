# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""Disposable native writer and optional comparison with the Updatecli trial."""

import re
import sys
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import trial
import yaml


def native(stage, edits, values, fault):
    for key, (name, file, _, _, _) in edits.items():
        path = stage / file
        text = path.read_bytes().decode()
        if file.endswith(".yml"):
            root = yaml.compose(text, Loader=yaml.SafeLoader)
            (node,) = [v for k, v in root.value if k.value == key]
            if not isinstance(node, yaml.ScalarNode) or node.style != '"':
                raise ValueError(key)
            start, end = node.start_mark.index + 1, node.end_mark.index - 1
            if text[start:end] != node.value:
                raise ValueError(key)
        else:
            expr = (
                rf'^{re.escape(key)} := "([0-9.]+)"$'
                if file.endswith(".just")
                else r"^([a-f0-9]{40})$"
            )
            (match,) = re.finditer(expr, text, re.MULTILINE)
            start, end = match.span(1)
        path.write_bytes((text[:start] + values[name] + text[end:]).encode())
        if fault == "backend":
            raise RuntimeError("backend")


def guard_checks(update, values):
    for label, bad in [
        (
            "missing",
            trial.initial["defaults.yml"].replace(
                "netbird_server_proxy_version", "missing"
            ),
        ),
        (
            "duplicate",
            trial.initial["defaults.yml"] + 'netbird_server_version: "0.82.0"\n',
        ),
        ("split", trial.initial["defaults.yml"].replace("0.82.0", "0.81.0", 1)),
    ]:
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            files = trial.initial | {
                "defaults.yml": bad,
                ".versions-holds.yml": "holds: {}",
            }
            for file, data in files.items():
                (base / file).write_text(data)
            try:
                update(base, values)
            except ValueError:
                pass
            else:
                raise AssertionError(label)
            assert all((base / f).read_bytes() == v.encode() for f, v in files.items())
    print("missing, duplicate and split pins rejected without changes")


if __name__ == "__main__":
    values = (
        {n: trial.discover(d) for n, d in trial.deps.items()}
        if "--live" in sys.argv
        else trial.snapshot
    )
    update = partial(trial.update, writer=native)
    guard_checks(update, values)
    results = trial.trial(update, values)
    if "--compare" in sys.argv:
        guard_checks(trial.update, values)
        baseline = trial.trial(trial.update, values)
        assert results == baseline
        print(
            "Both plans and all three files match byte for byte with and without the hold"
        )
