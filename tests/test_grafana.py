import json
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError

import pytest
from click.testing import CliRunner

from frkl_versions import sources
from frkl_versions.cli import main

URL = "https://grafana.com/grafana/dashboards/1860"
MANIFEST = """dependencies:
  node-exporter-full:
    grafana: 1860
    revision: 46
    owner: monitoring
"""
# A local copy with customized queries; its own version fields are unrelated to the
# upstream revision and must never be read or rewritten.
DASHBOARD = b'{"title": "Nodes", "version": 3, "schemaVersion": 39, "panels": []}\r\n'


@pytest.fixture
def upstream(monkeypatch):
    state = {"revision": 46}
    seen = []

    def urlopen(request, timeout):
        seen.append(request.full_url)
        if state["revision"] is None:
            raise HTTPError(request.full_url, 404, "Not Found", Message(), None)
        return BytesIO(json.dumps({"id": 1860, **state}).encode())

    monkeypatch.setattr(sources, "urlopen", urlopen)
    return state, seen


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "versions.yml").write_text(MANIFEST)
    (tmp_path / "dashboards").mkdir()
    (tmp_path / "dashboards/node.json").write_bytes(DASHBOARD)
    return tmp_path


def unchanged(repo):
    return (repo / "versions.yml").read_text() == MANIFEST and (
        repo / "dashboards/node.json"
    ).read_bytes() == DASHBOARD


def test_current_revision(call, upstream, repo):
    _, seen = upstream
    row = call("check")["dependencies"]["node-exporter-full"]
    assert row == {
        "action": "current",
        "available": "46",
        "current": "46",
        "holds": {},
        "major": False,
        "owner": "monitoring",
        "selected": "46",
        "url": URL,
    }
    assert seen == ["https://grafana.com/api/dashboards/1860"]


def test_newer_revision_flags_review_and_update_keeps_files(call, upstream, repo):
    state, _ = upstream
    state["revision"] = 47
    row = call("check")["dependencies"]["node-exporter-full"]
    assert (row["current"], row["available"], row["action"]) == ("46", "47", "review")
    result = call("update")
    assert result["dependencies"]["node-exporter-full"]["selected"] == "46"
    assert not result["files"] and not result["applied"] and not result["failed"]
    assert unchanged(repo)


def test_terminal_output_links_upstream(upstream, repo, monkeypatch):
    upstream[0]["revision"] = 47
    monkeypatch.setenv("COLUMNS", "160")
    result = CliRunner().invoke(main, ["check"])
    assert result.exit_code == 0
    assert "46" in result.output and "47" in result.output
    assert "review" in result.output and URL in result.output


def test_unavailable_lookup_is_unresolved(call, upstream, repo):
    upstream[0]["revision"] = None
    row = call("update", code=1)["dependencies"]["node-exporter-full"]
    assert row["action"] == "blocked" and "404" in row["error"]
    assert unchanged(repo)


def test_recorded_revision_ahead_of_upstream(call, upstream, repo):
    upstream[0]["revision"] = 45
    row = call("check", code=1)["dependencies"]["node-exporter-full"]
    assert "ahead of upstream" in row["error"]


def test_dashboard_without_upstream_id_is_left_alone(call, upstream, repo):
    _, seen = upstream
    local = repo / "dashboards/in-house.json"
    local.write_bytes(DASHBOARD)
    result = call("update")
    assert set(result["dependencies"]) == {"node-exporter-full"}
    assert len(seen) == 1 and not result["files"]
    assert local.read_bytes() == DASHBOARD and unchanged(repo)


@pytest.mark.parametrize(
    "manifest",
    [
        MANIFEST.replace("    revision: 46\n", ""),
        MANIFEST.replace("revision: 46", "revision: '46'"),
        MANIFEST.replace("grafana: 1860", "grafana: abc"),
        MANIFEST.replace("grafana: 1860", "grafana: true"),
        MANIFEST + "    file: dashboards/node.json\n",
        MANIFEST + "    group: monitoring\n",
        MANIFEST + "    release: grafana/grafana\n",
        MANIFEST.replace("grafana: 1860", "release: a/b"),
    ],
)
def test_invalid_declarations(call, repo, manifest):
    (repo / "versions.yml").write_text(manifest)
    assert call("check", code=1)["error"]
