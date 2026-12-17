import json
from io import BytesIO
from urllib.error import URLError

import pytest

from frkl_versions import sources

PIN = "template/.just/versions.just"
MANIFEST = """dependencies:
  frkl-versions:
    pypi: Frkl_Versions
    targets:
      - file: template/.just/versions.just
        pattern: '^cli_version := "(?P<version>[0-9.]+)"$'
"""


def dist(version, yanked=False, kind="whl"):
    filename = (
        f"frkl_versions-{version}-py3-none-any.whl"
        if kind == "whl"
        else f"frkl_versions-{version}.tar.gz"
    )
    return {"filename": filename, "yanked": yanked}


@pytest.fixture
def index(monkeypatch):
    """Serve a mocked PyPI simple index; tests edit the file list in place."""
    files = [dist("0.2.0"), dist("0.2.0", kind="sdist"), dist("0.3.0rc1")]
    seen = []

    def urlopen(request, timeout):
        seen.append((request.full_url, request.get_header("Accept")))
        if files is None:
            raise URLError("offline")
        return BytesIO(json.dumps({"meta": {}, "files": files}).encode())

    monkeypatch.setattr(sources, "urlopen", urlopen)
    return files, seen


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "versions.yml").write_text(MANIFEST)
    (tmp_path / "template/.just").mkdir(parents=True)
    (tmp_path / PIN).write_text('cli_version := "0.2.0"\n')
    return tmp_path


def test_ignores_prereleases_dev_and_yanked(call, index, repo):
    files, seen = index
    files += [
        dist("0.4.0", yanked="broken upload"),
        dist("0.4.0", yanked=True, kind="sdist"),
        dist("0.5.0.dev1"),
        {"filename": "frkl_versions-9.0.0.exe", "yanked": False},
    ]
    row = call("check")["dependencies"]["frkl-versions"]
    assert (row["current"], row["available"], row["action"]) == (
        "0.2.0",
        "0.2.0",
        "current",
    )
    assert seen[0] == (
        "https://pypi.org/simple/frkl-versions/",
        "application/vnd.pypi.simple.v1+json",
    )


def test_offers_release_once_published(call, index, repo):
    files, _ = index
    files += [dist("0.3.0", yanked=True), dist("0.3.0", kind="sdist")]
    row = call("check")["dependencies"]["frkl-versions"]
    assert (row["available"], row["action"]) == ("0.3.0", "update")
    assert call("update")["files"] == [PIN]
    assert (repo / PIN).read_text() == 'cli_version := "0.3.0"\n'


def test_readonly_pin_reports_but_stays(call, index, repo):
    files, _ = index
    files.append(dist("0.3.0"))
    manifest = repo / "versions.yml"
    manifest.write_text(
        MANIFEST.replace(
            "    pypi:", "    readonly: true\n    owner: template\n    pypi:"
        )
    )
    row = call("update")["dependencies"]["frkl-versions"]
    assert (row["owner"], row["available"], row["action"]) == (
        "template",
        "0.3.0",
        "external",
    )
    assert (repo / PIN).read_text() == 'cli_version := "0.2.0"\n'


@pytest.mark.parametrize("files", [None, [], [dist("1.0.0", yanked=True)]])
def test_unresolved(call, monkeypatch, repo, index, files):
    available, _ = index
    if files is None:
        monkeypatch.setattr(
            sources, "urlopen", lambda r, timeout: (_ for _ in ()).throw(URLError("x"))
        )
    else:
        available[:] = files
    row = call("update", code=1)["dependencies"]["frkl-versions"]
    assert row["action"] == "blocked"
    assert (repo / PIN).read_text() == 'cli_version := "0.2.0"\n'


@pytest.mark.parametrize(
    "extra", ["    tags: true\n", "    branch: main\n", "    git: x\n"]
)
def test_rejects_git_settings(call, repo, extra):
    manifest = repo / "versions.yml"
    manifest.write_text(MANIFEST.replace("    targets:", extra + "    targets:"))
    assert call("check", code=1)["error"]


def test_rejects_invalid_name(call, repo):
    (repo / "versions.yml").write_text(MANIFEST.replace("Frkl_Versions", "../x"))
    row = call("check", code=1)["dependencies"]["frkl-versions"]
    assert "invalid PyPI project name" in row["error"]
