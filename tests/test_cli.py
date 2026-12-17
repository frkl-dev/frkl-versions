import subprocess

import pytest
import yaml
from click.testing import CliRunner

from frkl_versions import files, sources
from frkl_versions.cli import main


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "versions.yml").write_text("""include: service.yml
dependencies:
  app:
    release: acme/app
    file: defaults.yml
    keys: [server, proxy]
""")
    (tmp_path / "service.yml").write_text("""dependencies:
  ui:
    release: acme/ui
    targets:
      - file: service.just
        pattern: '^ref := "(?P<version>[^"]+)"$'
""")
    (tmp_path / "defaults.yml").write_bytes(
        b"# x\r\nserver: '1.0.0' # a\r\n\r\nproxy: 1.0.0\r\n"
    )
    (tmp_path / "service.just").write_text('ref := "1.0.0"\n')
    monkeypatch.setattr(sources, "lookup", lambda d: "2.0.0")
    return tmp_path


def test_cycle(call, repo):
    path = repo / "defaults.yml"
    original = path.read_bytes()
    for args in (["check"], ["plan"], ["update", "--dry-run"]):
        result = call(*args)
        assert not result["applied"] and result["dependencies"]["app"]["major"]
        assert path.read_bytes() == original
    call("hold", "app", "--reason", "waiting")
    assert call("update")["files"] == ["service.just"]
    assert path.read_bytes() == original
    assert (repo / "service.just").read_text() == 'ref := "2.0.0"\n'
    call("unhold", "app")
    assert not (repo / ".versions-holds.yml").exists()
    assert call("update", "app")["applied"]
    assert path.read_bytes() == original.replace(b"1.0.0", b"2.0.0")
    assert not call("update")["files"]


@pytest.mark.parametrize(
    "bad",
    [
        "server: 1.0.0",
        "server: 1.0.0\nserver: 1.0.0\nproxy: 1.0.0",
        "server: 1.0.0\nproxy: 1.2.0",
    ],
)
def test_failed_plan(call, repo, bad):
    (repo / "defaults.yml").write_text(bad)
    assert not call("update", code=1)["applied"]
    assert "1.0.0" in (repo / "service.just").read_text()
    assert call("update", "--allow-partial", code=1)["applied"]
    assert (repo / "defaults.yml").read_text() == bad


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ('a\r\nref := "1.0.0"\r\nb\r\n', "2.0.0", 'a\r\nref := "2.0.0"\r\nb\r\n'),
        ('ref := "1.0.0"\r\n', "2.0.0", 'ref := "2.0.0"\r\n'),
        ('ref := "1.0.0"', "2.0.0", 'ref := "2.0.0"'),
        ("1.0.0\r\n", "2.0.0", "2.0.0\r\n"),
    ],
)
def test_crlf_patterns(text, value, expected):
    target = {"pattern": '^ref := "(?P<version>[^"]+)"$'} if "ref" in text else {}
    assert files.edit(text, target, value) == ("1.0.0", expected)


def test_rollback(call, repo, monkeypatch):
    real = files.replace

    def fail(path, data):
        if path.name == "service.just":
            raise OSError("test failure")
        real(path, data)

    monkeypatch.setattr(files, "replace", fail)
    assert call("update", code=1)["error"] == "test failure"
    assert "2.0.0" not in (repo / "defaults.yml").read_text()


def test_collection(call, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    up = tmp_path / "up"
    up.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.org", *args],
            cwd=up,
            text=True,
        ).strip()

    git("init", "-b", "main")
    for tag in ["1.0.0", "1.1.0", "1.2.0rc1"]:
        (up / "role.yml").write_text(f'server: "{tag}"\n')
        git("add", ".")
        git("commit", "-m", tag)
        git("tag", tag)
    (tmp_path / "versions.yml").write_text(
        yaml.safe_dump(
            {
                "dependencies": {
                    "collection": {"git": str(up), "tags": True, "file": "ref"},
                    "app": {
                        "git": str(up),
                        "tags": True,
                        "inherits": "collection",
                        "file": "role.yml",
                        "keys": ["server"],
                        "overrides": "settings.yml",
                    },
                    "revision": {"git": str(up), "branch": "main", "file": "sha"},
                }
            }
        )
    )
    ref = tmp_path / "ref"
    ref.write_text("1.0.0\n")
    (tmp_path / "sha").write_text(git("rev-parse", "HEAD~1") + "\n")
    call("hold", "app")
    call("update", code=1)
    assert ref.read_text() == "1.0.0\n"
    call("unhold", "app")
    call("update", "app", "--override")
    settings = tmp_path / "settings.yml"
    assert settings.read_text() == 'server: "1.1.0"\n'
    assert ref.read_text() == "1.0.0\n"
    result = call("update")
    assert result["dependencies"]["app"]["action"] == "retire override"
    assert settings.read_text() == ""
    assert ref.read_text() == "1.1.0\n"
    assert (tmp_path / "sha").read_text() == git("rev-parse", "HEAD") + "\n"
    settings.write_text("server: 1.0.0\n")
    assert call("update")["dependencies"]["app"]["action"] == "review override"
    assert settings.read_text() == "server: 1.0.0\n"


def test_group_and_exclude(call, repo):
    for name in ("versions.yml", "service.yml"):
        path = repo / name
        path.write_text(
            path.read_text().replace("    release:", "    group: suite\n    release:")
        )
    assert not call("update", "app", "--exclude", "ui")["applied"]
    call("hold", "ui")
    assert not call("update", "app")["applied"]
    call("unhold", "ui")
    assert len(call("update", "ui")["files"]) == 2


def test_readonly_and_stale(call, repo):
    manifest = repo / "versions.yml"
    manifest.write_text(
        manifest.read_text().replace(
            "    release:", "    readonly: true\n    owner: template\n    release:"
        )
    )
    row = call("update", "app")["dependencies"]["app"]
    assert row["owner"] == "template" and row["action"] == "external"
    fs = files.Files(repo)
    fs.read("service.just")
    fs.stage("service.just", "replacement")
    (repo / "service.just").write_text("local edit")
    with pytest.raises(ValueError, match="changed during planning"):
        fs.apply(repo)
    assert (repo / "service.just").read_text() == "local edit"


def test_reject_outside_files(call, repo):
    (repo / "versions.yml").write_text("include: ../oops.yml")
    assert "unsafe path" in call("update", code=1)["error"]


@pytest.mark.parametrize(
    ("name", "safe"),
    [
        ("a/b/pins.yml", True),
        ("a/.hidden/pins.yml", True),
        ("a\\b", False),
        ("./a", False),
        ("a//b", False),
        ("a/", False),
        ("a/../b", False),
        ("/etc/hosts", False),
        (".git/config", False),
    ],
)
def test_manifest_paths_are_posix_on_every_platform(tmp_path, name, safe):
    fs = files.Files(tmp_path)
    if safe:
        assert fs.path(name) == tmp_path.resolve().joinpath(*name.split("/"))
    else:
        with pytest.raises(ValueError, match="unsafe path"):
            fs.path(name)


def test_github(monkeypatch):
    from io import BytesIO

    monkeypatch.setattr(
        sources,
        "urlopen",
        lambda request, timeout: BytesIO(b'{"tag_name":"v2026.11.7"}'),
    )
    assert sources.lookup({"release": "demo/project"}) == "2026.11.7"


def test_scope_selection(call, repo):
    for file, scope in [("versions.yml", "baseline"), ("service.yml", "service")]:
        p = repo / file
        p.write_text(f"scope: {scope}\n" + p.read_text())
    assert set(call("check", "baseline")["dependencies"]) == {"app"}
    assert call("update", "service")["files"] == ["service.just"]
    assert call("update", "--dry-run")["files"] == ["defaults.yml"]
    call("update", "unknown", code=1)


def test_empty_scope_never_selects_other_pins(call, repo):
    (repo / "service.yml").write_text("scope: service\ndependencies: {}\n")
    result = call("update", "service")
    assert result["dependencies"] == {} and not result["applied"]


def test_narrow_output_keeps_identifiers(repo, monkeypatch):
    manifest = repo / "versions.yml"
    manifest.write_text(manifest.read_text().replace("app:", "netbird-dashboard:"))
    monkeypatch.setenv("COLUMNS", "80")
    result = CliRunner().invoke(main, ["check"])
    assert result.exit_code == 0
    assert "netbird-dashboard" in result.output
