"""Read-only lookups. A bare repository holds proposed collection defaults."""

import json
import os
import re
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen

from packaging.version import InvalidVersion, Version


def git(*args, cwd=None):
    return subprocess.check_output(
        ["git", "-c", "protocol.ext.allow=never", *args],
        cwd=cwd,
        timeout=45,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        stderr=subprocess.PIPE,
    ).decode()


def remote(source):
    url = source.get("git") or os.environ[source["tags_env"]]
    if not url or url.startswith("-") or "::" in url:
        raise ValueError("invalid Git remote")
    return url


def lookup(source):
    if "release" in source:
        repo = source["release"]
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise ValueError("expected owner/repo")
        request = Request(f"https://api.github.com/repos/{repo}/releases/latest")
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
        if data.get("draft") or data.get("prerelease"):
            raise ValueError("unstable release")
        tag = data["tag_name"]
    elif "branch" in source:
        ref = "refs/heads/" + source["branch"]
        git("check-ref-format", ref)
        (line,) = git("ls-remote", "--exit-code", remote(source), ref).splitlines()
        sha, found = line.split()
        if found != ref or not re.fullmatch("[0-9a-f]{40}", sha):
            raise ValueError("invalid branch result")
        return sha
    else:
        tags = []
        for line in git("ls-remote", "--tags", "--refs", remote(source)).splitlines():
            item = line.split()[1].removeprefix("refs/tags/")
            if not item.startswith(source.get("prefix", "")):
                continue
            try:
                v = Version(item.removeprefix(source.get("prefix", "")))
            except InvalidVersion:
                continue
            if not v.is_prerelease:
                tags.append((v, item))
        if not tags:
            raise ValueError("no stable tags")
        _, tag = max(tags)
    result = tag.removeprefix(
        source.get("strip_prefix", "v" if "release" in source else "")
    )
    if not re.fullmatch(r"[a-zA-Z0-9.+_-]+", result) or Version(result).is_prerelease:
        raise ValueError("unsupported release")
    return result


class Defaults:
    def __init__(self, tmp):
        self.repo = Path(tmp) / "upstream"
        self.refs = {}

    def read(self, source, version, path):
        url = remote(source)
        ref = (
            version
            if "branch" in source
            else "refs/tags/" + source.get("strip_prefix", "") + version
        )
        if not re.fullmatch(r"refs/tags/[\w.+/-]+|[a-f0-9]{40}", ref):
            raise ValueError("invalid revision")
        if not self.repo.exists():
            git("init", "--bare", "--quiet", str(self.repo))
        if (url, ref) not in self.refs:
            git(
                "fetch",
                "--quiet",
                "--no-tags",
                "--depth=1",
                url if not Path(url).exists() else str(Path(url).resolve()),
                ref,
                cwd=self.repo,
            )
            self.refs[url, ref] = git(
                "rev-parse", "FETCH_HEAD^{commit}", cwd=self.repo
            ).strip()
        return git("show", self.refs[url, ref] + ":" + path, cwd=self.repo)
