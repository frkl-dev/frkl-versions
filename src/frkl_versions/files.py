"""Preserve original bytes outside explicitly selected pins."""

import os
import re
from bisect import bisect_left
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile

import yaml


class Loader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(node.value) != len(result):
            raise ValueError("duplicate YAML key")
        return result


def mapping(text):
    data = yaml.load(text, Loader=Loader)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("expected YAML mapping")
    return data


def edit(text, target, value=None, *, override=False, remove=False):
    key = target.get("key")
    if key:
        data = mapping(text)
        if key not in data:
            if not override:
                raise ValueError(f"missing key {key}")
            if value is None:
                return None, text
            newline = "\r\n" if "\r\n" in text else "\n"
            out = (
                text
                + ("" if not text or text.endswith("\n") else newline)
                + f'{key}: "{value}"'
                + newline
            )
            if mapping(out).get(key) != value:
                raise ValueError("cannot add override")
            return None, out
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        k, node = next((k, n) for k, n in root.value if k.value == key)
        if (
            not isinstance(node, yaml.ScalarNode)
            or node.style not in ('"', "'", None)
            or node.start_mark.line != k.start_mark.line
        ):
            raise ValueError(f"unsupported YAML pin {key}")
        offset = int(bool(node.style))
        start = node.start_mark.index + offset
        end = node.end_mark.index - offset
        if text[start:end] != node.value:
            raise ValueError("expected simple scalar")
        if remove:
            begin = text.rfind("\n", 0, k.start_mark.index) + 1
            stop = text.find("\n", end)
            out = text[:begin] + (text[stop + 1 :] if stop != -1 else "")
            del data[key]
            if mapping(out) != data:
                raise ValueError("cannot safely remove override")
            return node.value, out
    else:
        pattern = target.get("pattern", r"\A(?P<version>\S+)(?:\r?\n)?\Z")
        # Match on LF line endings so `$` works in CRLF files, then map the span
        # back onto the original text, whose line endings stay untouched.
        crlf = [m.start() - i for i, m in enumerate(re.finditer("\r\n", text))]
        hits = list(re.finditer(pattern, text.replace("\r\n", "\n"), re.M))
        if len(hits) != 1 or "version" not in hits[0].groupdict():
            raise ValueError("expected one match with a named version group")
        start, end = (i + bisect_left(crlf, i) for i in hits[0].span("version"))
        if start < 0 or end <= start:
            raise ValueError("empty version")
    old = text[start:end]
    out = text if value is None else text[:start] + value + text[end:]
    if value is not None and key and str(mapping(out)[key]) != value:
        raise ValueError("invalid scalar replacement")
    return old, out


def replace(path, data):
    if data is None:
        path.unlink()
        return
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            tmp = Path(file.name)
            file.write(data)
        if path.exists():
            tmp.chmod(path.stat().st_mode & 0o777)
        os.replace(tmp, path)
    finally:
        if "tmp" in locals():
            tmp.unlink(missing_ok=True)


class Files:
    def __init__(self, root):
        self.root = root.resolve()
        self.before = {}
        self.pending = {}

    def path(self, name):
        # Manifest paths are POSIX-style on every platform: comparing against the
        # native Path would turn "a/b" into "a\\b" on Windows and reject it.
        p = self.root / name
        if (
            Path(name).is_absolute()
            or "\\" in name
            or str(PurePosixPath(name)) != name
            or p.resolve() != p
            or not p.is_relative_to(self.root)
            or ".git" in p.parts
        ):
            raise ValueError(f"unsafe path {name}")
        return p

    def read(self, name, optional=False):
        if name not in self.before:
            p = self.path(name)
            self.before[name] = None if optional and not p.exists() else p.read_bytes()
        return (self.pending.get(name, self.before[name]) or b"").decode()

    def stage(self, name, text):
        if name not in self.before:
            raise ValueError("unread input")
        data = text.encode() if text is not None else None
        if data != self.before[name]:
            self.pending[name] = data
        else:
            self.pending.pop(name, None)

    def apply(self, tmp):
        for i, data in enumerate(self.pending.values()):
            if data is not None:
                (tmp / str(i)).write_bytes(data)
        written = []
        try:
            for name in self.before:
                self.guard(name)
            for i, (name, data) in enumerate(self.pending.items()):
                self.guard(name)
                replace(
                    self.path(name),
                    None if data is None else (tmp / str(i)).read_bytes(),
                )
                written.append(name)
        except BaseException:
            for name in reversed(written):
                replace(self.path(name), self.before[name])
            raise

    def guard(self, name):
        p = self.path(name)
        if (p.read_bytes() if p.exists() else None) != self.before[name]:
            raise ValueError(f"changed during planning: {name}")
