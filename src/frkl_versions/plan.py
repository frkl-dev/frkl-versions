"""Plan changes by connected dependency group."""

import re
import subprocess

import yaml
from packaging.version import Version

from . import sources
from .files import edit, mapping

HOLDS = ".versions-holds.yml"
SOURCES = ("release", "git", "tags_env", "pypi", "grafana")
ERRORS = (
    ValueError,
    TypeError,
    KeyError,
    OSError,
    subprocess.SubprocessError,
    yaml.YAMLError,
    re.error,
    AttributeError,
    IndexError,
)


def git_source(d):
    return "git" in d or "tags_env" in d


def config(files, filename):
    seen = set()
    deps = {}
    scopes: dict[str, set[str]] = {}

    def load(name):
        if name in seen:
            raise ValueError("duplicate include")
        seen.add(name)
        doc = mapping(files.read(name))
        if set(doc) - {"include", "dependencies", "scope"}:
            raise ValueError(f"unknown configuration key in {name}")
        scope = doc.get("scope")
        if scope is not None:
            if not isinstance(scope, str) or not re.fullmatch(r"[\w.-]+", scope):
                raise ValueError(f"invalid scope {scope}")
            scopes.setdefault(scope, set()).update(doc.get("dependencies", {}))
        includes = doc.get("include", [])
        for child in [includes] if isinstance(includes, str) else includes:
            load(child)
        for key, d in doc.get("dependencies", {}).items():
            if key in deps or not re.fullmatch(r"[\w.-]+", key):
                raise ValueError(f"duplicate or invalid dependency {key}")
            if set(d) - {
                "git",
                "branch",
                "tags",
                "tags_env",
                "release",
                "strip_prefix",
                "prefix",
                "targets",
                "file",
                "keys",
                "group",
                "inherits",
                "overrides",
                "owner",
                "readonly",
                "pypi",
                "grafana",
                "revision",
            }:
                raise ValueError(f"unknown setting for {key}")
            if sum(k in d for k in SOURCES) != 1:
                raise ValueError(f"one source required for {key}")
            if "git" in d and bool(d.get("tags")) == bool(d.get("branch")):
                raise ValueError(f"choose tags or branch for {key}")
            if not git_source(d) and ("branch" in d or "tags" in d):
                raise ValueError("Git selectors require a Git source")
            if "grafana" in d or "revision" in d:
                # The recorded revision lives in the manifest and is only ever
                # reported: the maintainer advances it after merging upstream.
                if set(d) - {"grafana", "revision", "owner"} or "grafana" not in d:
                    raise ValueError(f"{key}: Grafana dashboards take only an owner")
                for field in ("grafana", "revision"):
                    value = d.get(field)
                    if isinstance(value, bool) or not isinstance(value, int):
                        raise ValueError(f"{key}: {field} must be a number")
                d["targets"] = []
                deps[key] = d
                continue
            if "targets" in d and ("keys" in d or "file" in d):
                raise ValueError("use targets or file, not both")
            if "targets" not in d:
                d["targets"] = [
                    {"file": d["file"], "key": k} for k in d.get("keys", [None])
                ]
            if not d["targets"]:
                raise ValueError("missing target")
            deps[key] = d

    load(filename)
    if scopes.keys() & deps.keys():
        raise ValueError("ambiguous dependency and scope names")
    claimed = set()
    for _name, d in deps.items():
        parent = d.get("inherits")
        if parent and (parent not in deps or deps[parent].get("inherits")):
            raise ValueError("expected a direct parent")
        for t in d["targets"]:
            if set(t) - {"file", "key", "pattern"} or (
                t.get("key") and t.get("pattern")
            ):
                raise ValueError("invalid target")
            if parent and not git_source(deps[parent]):
                raise ValueError("collection parents require Git tags or a branch")
            if parent and not t.get("key"):
                raise ValueError("inherited targets require YAML keys")
            file = d.get("overrides") if parent else t["file"]
            if file:
                files.path(file)
                pin = (file, t.get("key"), t.get("pattern"))
                if file in seen or file == HOLDS or pin in claimed:
                    raise ValueError(f"conflicting target {file}")
                claimed.add(pin)
    if not deps:
        raise ValueError("empty dependency manifest")
    return deps, scopes


def single(values):
    if len(set(values)) != 1:
        raise ValueError("inconsistent grouped pins")
    return values[0]


def current(files, d):
    if "grafana" in d:
        return str(d["revision"])
    return single([edit(files.read(t["file"]), t)[0] for t in d["targets"]])


def units(deps):
    groups = []
    for name, d in deps.items():
        related = {name}
        if d.get("inherits"):
            related.add(d["inherits"])
        if d.get("group"):
            related.update(
                n for n, other in deps.items() if other.get("group") == d["group"]
            )
        for group in groups.copy():
            if related & group:
                related |= group
                groups.remove(group)
        groups.append(related)
    return groups


def inherited(files, defaults, deps, d, rows, held, override):
    parent = d["inherits"]
    versions = rows[parent]
    file = d.get("overrides")
    if override and (held or not file or d.get("readonly")):
        raise ValueError("override unavailable or held")
    before = []
    after = []
    actions = set()
    for t in d["targets"]:

        def read(ref, target=t):
            return edit(defaults.read(deps[parent], ref, target["file"]), target)[0]

        old = read(versions["current"])
        new = read(versions["selected"])
        text = files.read(file, True) if file else ""
        pin = edit(text, t, override=True)[0]
        before.append(pin or old)
        if override:
            pin = override
            files.stage(file, edit(text, t, pin, override=True)[1])
            actions.add("override")
        if pin and pin == new and not held and not d.get("readonly"):
            files.stage(file, edit(files.read(file), t, remove=True)[1])
            pin = None
            actions.add("retire override")
        elif pin and not override:
            actions.add(
                "review override" if Version(str(new)) > Version(pin) else "overridden"
            )
        after.append(pin or new)
    old, new = single(before), single(after)
    if override and Version(new) < Version(old):
        raise ValueError("refusing override downgrade")
    if held and old != new:
        raise ValueError("held inherited version would change")
    return old, new, ", ".join(sorted(actions)) or "inherited"


def plan(files, deps, scopes, holds, options, tmp):
    rows: dict[str, dict] = {}
    defaults = sources.Defaults(tmp)
    names = set(options["names"])
    if not options["override"]:
        for scope in names & scopes.keys():
            names.remove(scope)
            names.update(scopes[scope])
    exclude = set(options["exclude"])
    if (names | exclude | set(holds)) - deps.keys():
        raise ValueError("unknown dependency or hold")
    if options["override"] and (
        len(names) != 1 or not deps[next(iter(names))].get("inherits")
    ):
        raise ValueError("select one inherited dependency to override")
    changing = options["command"] == "update"
    failed = False
    for group in units(deps):
        if options["names"] and not group & names:
            continue
        saved = files.pending.copy()
        order = sorted(group, key=lambda n: (bool(deps[n].get("inherits")), n))
        name = order[0]
        try:
            for name in order:
                d = deps[name]
                parent = d.get("inherits")
                peers = {
                    n
                    for n in group
                    if n == name
                    or (d.get("group") and deps[n].get("group") == d["group"])
                }
                # A child-only request cannot move the parent pin. Avoid resolving
                # unrelated siblings unless their defaults could change.
                if (
                    parent
                    and names
                    and not names & peers
                    and parent not in names
                    and rows[parent]["current"] == rows[parent]["selected"]
                ):
                    continue
                held = sorted(peers & holds.keys())
                excluded = bool(peers & exclude)
                source = sources.lookup(d)
                locked = bool(
                    held or excluded or any(deps[n].get("readonly") for n in peers)
                )
                if parent:
                    explicit = options["override"] and bool(peers & names)
                    old, new, action = inherited(
                        files,
                        defaults,
                        deps,
                        d,
                        rows,
                        locked,
                        source if explicit else None,
                    )
                elif "grafana" in d:
                    old = new = current(files, d)
                    if int(old) > int(source):
                        raise ValueError("recorded revision is ahead of upstream")
                    action = "current" if old == source else "review"
                else:
                    old = current(files, d)
                    choose = not locked and (not names or bool(names & peers))
                    new = source if choose else old
                    action = (
                        "current"
                        if old == source
                        else "update"
                        if choose
                        else "external"
                        if locked
                        else "unchanged"
                    )
                    if new != old:
                        if not d.get("branch") and Version(new) < Version(old):
                            raise ValueError("refusing downgrade")
                        for t in d["targets"]:
                            file = t["file"]
                            files.stage(file, edit(files.read(file), t, new)[1])
                        if current(files, d) != new:
                            raise ValueError("failed post-edit validation")
                if (
                    action == "inherited"
                    and new != source
                    and d.get("overrides")
                    and not locked
                ):
                    action = "override available"
                if held:
                    action = "held"
                elif excluded:
                    action = "excluded"
                rows[name] = dict(
                    owner=d.get("owner", parent or "local"),
                    current=old,
                    available=source,
                    selected=new,
                    action=action,
                    holds={h: holds[h] for h in held},
                    major=bool(
                        not d.get("branch")
                        and old != new
                        and Version(old).major != Version(new).major
                    ),
                )
                if "grafana" in d:
                    rows[name]["url"] = (
                        f"https://grafana.com/grafana/dashboards/{d['grafana']}"
                    )
            for n in order:
                if (
                    not deps[n].get("inherits")
                    and current(files, deps[n]) != rows[n]["selected"]
                ):
                    raise ValueError("conflicting edits")
        except ERRORS as exc:
            files.pending = saved
            failed = True
            msg = (
                "Git lookup failed"
                if isinstance(exc, subprocess.SubprocessError)
                else str(exc)
            )
            for n in order:
                rows[n] = {"action": "blocked", "error": f"{name}: {msg}"}
    for n, r in rows.items():
        if (
            "selected" in r
            and not deps[n].get("inherits")
            and current(files, deps[n]) != r["selected"]
        ):
            raise ValueError("overlapping edits")
    apply = (
        changing and not options["dry_run"] and (not failed or options["allow_partial"])
    )
    if apply:
        files.apply(tmp)
    return dict(
        dependencies=rows,
        files=sorted(files.pending),
        applied=bool(apply and files.pending),
        failed=failed,
    )
