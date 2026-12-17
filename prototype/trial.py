# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""Throwaway trial. Only temporary files can be updated."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

root = Path(__file__).resolve().parent
config = yaml.safe_load((root / "versions.yml").read_text())
deps = (
    config["dependencies"]
    | yaml.safe_load((root / config["include"]).read_text())["dependencies"]
)
snapshot = {
    "netbird": "0.85.1",
    "crowdsec-web": "2026.12.8",
    "core": "0.3.0",
    "mash": "e70e307fe76fe31004ae3850543b19f4a8111a51",
}
initial = {
    "defaults.yml": '# test\nnetbird_server_version: "0.82.0"\nnetbird_server_proxy_version: "0.82.0"\n\nnetbird_server_crowdsec_web_ui_version: "2026.11.7"\n',
    "service.just": 'core_services_ref := "0.2.0"\n',
    "mash-ref": "c61e099afba918d4f2c7ab666d428fe741e9c8aa\n",
}


def discover(d):
    def run(*cmd):
        return subprocess.check_output(cmd, text=True, timeout=25).strip()

    if "release" in d:
        return json.loads(
            run(
                "curl",
                "-fsSL",
                "https://api.github.com/repos/" + d["release"] + "/releases/latest",
            )
        )["tag_name"].removeprefix("v")
    if "tags_env" in d:
        refs = run("git", "ls-remote", "--tags", "--refs", os.environ[d["tags_env"]])
        return max(
            re.findall(r"refs/tags/(\d+\.\d+\.\d+)$", refs, re.MULTILINE),
            key=lambda s: tuple(map(int, s.split("."))),
        )
    return run(
        "git", "ls-remote", "--exit-code", d["git"], "refs/heads/" + d["branch"]
    ).split()[0]


def updatecli(stage, edits, values, fault):
    targets = {}
    for key, (name, f, pattern, prefix, suffix) in edits.items():
        targets[key] = {
            "kind": "file",
            "sourceid": name,
            "spec": {
                "file": f,
                "matchpattern": pattern,
                "replacepattern": prefix + '{{ source "' + name + '" }}' + suffix,
            },
        }
    if fault == "backend":
        targets["broken"] = {
            "kind": "yaml",
            "sourceid": "core",
            "dependson": ["core_services_ref"],
            "spec": {"file": "missing.yml", "key": "$.missing"},
        }
    (stage / "values.yml").write_text(yaml.safe_dump(values))
    sources = {
        n: {"kind": "yaml", "spec": {"file": "values.yml", "key": "$." + n}}
        for n in values
    }
    (stage / "updatecli.yaml").write_text(
        yaml.safe_dump({"name": "trial", "sources": sources, "targets": targets})
    )
    proc = subprocess.run(
        [
            "updatecli",
            "pipeline",
            "apply",
            "--commit=false",
            "--push=false",
            "--disable-udash-report",
            "--disable-version-check",
            "--disable-changelog",
        ],
        check=False,
        cwd=stage,
        timeout=25,
        capture_output=True,
        text=True,
    )
    if proc.returncode:
        if fault == "backend" and "missing.yml" in proc.stdout + proc.stderr:
            raise RuntimeError("backend")
        raise ValueError(proc.stdout + proc.stderr)


def update(base, values, fault="", *, writer=updatecli):
    original = {f: (base / f).read_bytes() for f in initial}
    holds = yaml.safe_load((base / ".versions-holds.yml").read_text())["holds"]
    expected, targets, plan = {}, {}, {}
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for f, b in original.items():
            (stage / f).write_bytes(b)
            expected[f] = b.decode()
        for name, d in deps.items():
            f = d["file"]
            value = values[name]
            if not re.fullmatch(
                "[a-f0-9]{40}" if name == "mash" else r"\d+\.\d+\.\d+", value
            ):
                raise ValueError(name)
            old = []
            for key in d.get("keys", [""]):
                prefix = (
                    key + (' := "' if f == "service.just" else ': "') if key else ""
                )
                suffix = '"' if key else ""
                pattern = (
                    "(?m)^"
                    + prefix
                    + ("([0-9.]+)" if key else "([0-9a-f]{40})")
                    + suffix
                    + "$"
                )
                (current,) = re.findall(pattern, expected[f])
                old.append(current)
                if name in holds or current == value:
                    continue
                replacement = prefix + value + suffix
                expected[f] = re.sub(pattern, replacement, expected[f])
                targets[key or name] = (name, f, pattern, prefix, suffix)
            if len(set(old)) != 1:
                raise ValueError("inconsistent group")
            plan[name] = [
                old[0],
                value,
                "held" if name in holds else "current" if old[0] == value else "update",
            ]
        if not targets:
            return plan
        writer(stage, targets, values, fault)
        for f in original:
            if (stage / f).read_bytes() != expected[f].encode():
                raise ValueError("unexpected diff " + f)
        changed = []
        try:
            for f, b in original.items():
                dest = base / f
                if dest.read_bytes() != b:
                    raise ValueError("stale input")
                if expected[f].encode() == b:
                    continue
                changed.append(f)
                dest.write_bytes((stage / f).read_bytes())
                if fault == "write":
                    raise RuntimeError("write")
        except Exception:
            for f in changed:
                (base / f).write_bytes(original[f])
            raise
        return plan


def inherited(current, proposed, settings, held=False):
    """Simulate a consumer of the grouped collection defaults."""
    keys = deps["netbird"]["keys"]
    before = [settings.get(k, current[k]) for k in keys]
    after = [settings.get(k, proposed[k]) for k in keys]
    if len(set(after)) != 1 or (held and before != after):
        return "blocked", settings
    if held:
        return "held", settings
    remaining = dict(settings)
    for k in keys:
        if remaining.get(k) == proposed[k]:
            del remaining[k]
    if any(k in remaining for k in keys):
        return "review", remaining
    return "inherited", remaining


def trial(update=update, values=None):
    values = values or (
        {n: discover(d) for n, d in deps.items()} if "--live" in sys.argv else snapshot
    )
    with TemporaryDirectory() as t:
        base = Path(t)
        for f, data in initial.items():
            (base / f).write_text(data)
        h = base / ".versions-holds.yml"
        h.write_text("holds: {}")
        for fault in ["backend", "write"]:
            try:
                update(base, values, fault)
            except RuntimeError as err:
                assert str(err) == fault
            else:
                raise AssertionError(fault)
            assert all((base / f).read_text() == data for f, data in initial.items())
            print(fault, "failure preserved inputs")
        h.write_text("holds: {netbird: {reason: trial}}")
        held_plan = update(base, values)
        print(json.dumps(held_plan, indent=2))
        held_files = {f: (base / f).read_bytes() for f in initial}
        default = yaml.safe_load((base / "defaults.yml").read_text())
        assert all(default[k] == "0.82.0" for k in deps["netbird"]["keys"])
        h.write_text("holds: {}")
        released_plan = update(base, values)
        print(json.dumps(released_plan))
        default = yaml.safe_load((base / "defaults.yml").read_text())
        assert all(default[k] == values["netbird"] for k in deps["netbird"]["keys"])
        assert all(row[2] == "current" for row in update(base, values).values())
        before = yaml.safe_load(initial["defaults.yml"])
        keys = deps["netbird"]["keys"]
        matching = {k: default[k] for k in keys}
        older = {k: before[k] for k in keys}
        assert inherited(before, default, {}, True) == ("blocked", {})
        assert inherited(before, default, {}) == ("inherited", {})
        assert inherited(before, default, matching) == ("inherited", {})
        assert inherited(before, default, matching, True) == ("held", matching)
        assert inherited(before, default, older) == ("review", older)
        assert inherited(before, default, {keys[0]: before[keys[0]]})[0] == "blocked"
        print(
            "inherited changes, indirect hold, override retirement, review and split group passed"
        )
        print("group, hold, release, exact diffs and idempotency passed")
        return (
            held_plan,
            held_files,
            released_plan,
            {f: (base / f).read_bytes() for f in initial},
        )


if __name__ == "__main__":
    trial()
