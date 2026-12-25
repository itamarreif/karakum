"""Tests for `resume` and the shared `_resolve_session` slug/agent resolution.

Covers: bare-slug vs `<agent>/<slug>` disambiguation (used by resume/rm/clean/down),
resume reconstructing agent+project from the clones on disk, and the clone-label →
project-manifest match.
"""
from pathlib import Path
from types import SimpleNamespace

import click
import pytest
from click.testing import CliRunner

from karakum import cli


def _sess(agent, slug, labels, mem_branch=None):
    """A fake session. `mem_branch` is the scratchpad clone's branch — the launcher
    writes `<project>/<slug>` (or a bare `<slug>`) there, and resume reads it back.
    Pass None to simulate a clone whose branch can't be read, forcing the fallback."""
    def branch_for(label):
        if label != "scratchpad":
            return f"{agent}/{slug}"
        return mem_branch if mem_branch is not None else ""
    return SimpleNamespace(
        agent=agent, slug=slug, path=Path(f"/s/{agent}/{slug}"),
        clones=[SimpleNamespace(label=l, branch=branch_for(l)) for l in labels],
    )


def _patch_sessions(monkeypatch, sessions):
    """Fake cleanup.iter_sessions that honors the agent filter like the real one."""
    def fake_iter(agent=None):
        return [s for s in sessions if agent is None or s.agent == agent]
    monkeypatch.setattr(cli.cleanup, "iter_sessions", fake_iter)


def _capture_launch(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "_do_launch", lambda *a, **k: calls.append(a))
    return calls


def _patch_projects(monkeypatch, projects):
    """Fake the manifest lookup: project name -> the clone labels its repos get."""
    monkeypatch.setattr(cli, "_project_repo_labels",
                        lambda: {name: frozenset(labels) for name, labels in projects.items()})


def _text(res):
    return res.output + (res.stderr or "")


# --- _resolve_session -------------------------------------------------------

def test_resolve_single_match(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "fixes", ["scratchpad"])])
    assert cli._resolve_session("fixes").agent == "alice"


def test_resolve_ambiguous_bare_slug_errors(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "fixes", ["scratchpad"]),
                                  _sess("bob", "fixes", ["scratchpad"])])
    with pytest.raises(click.ClickException) as e:
        cli._resolve_session("fixes")
    assert "multiple agents" in e.value.message


def test_resolve_qualified_agent_slug_disambiguates(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "fixes", ["scratchpad"]),
                                  _sess("bob", "fixes", ["scratchpad"])])
    assert cli._resolve_session("bob/fixes").agent == "bob"


def test_resolve_no_match(monkeypatch):
    _patch_sessions(monkeypatch, [])
    with pytest.raises(click.ClickException):
        cli._resolve_session("nope")


# --- resume -----------------------------------------------------------------

def test_resume_memory_only(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "notes", ["scratchpad"], mem_branch="notes")])
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "notes"])
    assert res.exit_code == 0, _text(res)
    # _do_launch(agent, project, slug)
    assert calls[0] == ("alice", "-", "notes")


def test_resume_reads_the_project_off_the_memory_branch(monkeypatch):
    """The launcher recorded `<project>/<slug>` there, so no label lookup is needed."""
    _patch_sessions(monkeypatch, [_sess("alice", "fix-login", ["scratchpad", "webapp"],
                                        mem_branch="web/fix-login")])
    monkeypatch.setattr(cli, "_project_repo_labels",
                        lambda: (_ for _ in ()).throw(AssertionError("should not be consulted")))
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "fix-login"])
    assert res.exit_code == 0, _text(res)
    assert calls[0] == ("alice", "web", "fix-login")


def test_resume_multi_repo_project_reopens_from_one_name(monkeypatch):
    """One name reopens every repo the project declares."""
    _patch_sessions(monkeypatch, [_sess("alice", "big", ["scratchpad", "dewey", "mundaneum"],
                                        mem_branch="platform/big")])
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "big"])
    assert res.exit_code == 0, _text(res)
    assert calls[0] == ("alice", "platform", "big")


def test_resume_prefers_the_branch_over_an_ambiguous_label(monkeypatch):
    """If two manifests declare the same repo — not intended, but reachable
    mid-migration — the label alone can't tell them apart. The memory branch can:
    it is what the session was actually launched with."""
    _patch_sessions(monkeypatch, [_sess("alice", "w", ["scratchpad", "dewey"],
                                        mem_branch="dewey/w")])
    _patch_projects(monkeypatch, {"ai": {"dewey"}})  # the wrong answer
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "w"])
    assert res.exit_code == 0, _text(res)
    assert calls[0] == ("alice", "dewey", "w")


def test_resume_errors_when_clones_span_two_projects(monkeypatch):
    """One project per session — a session holding two predates that or was hand-made."""
    _patch_sessions(monkeypatch, [_sess("alice", "big", ["scratchpad", "webapp", "api"])])  # no mem branch -> fallback
    _patch_projects(monkeypatch, {"web": {"webapp"}, "svc": {"api"}})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "big"])
    assert res.exit_code != 0
    assert "declared by svc (api); web (webapp)" in _text(res)
    assert calls == []


def test_resume_errors_when_one_of_several_labels_is_unmappable(monkeypatch):
    """One unknown clone still fails the whole resume — a partial reopen would
    silently drop a repo the session was working on."""
    _patch_sessions(monkeypatch, [_sess("alice", "big", ["scratchpad", "webapp", "ghost"])])  # no mem branch -> fallback
    _patch_projects(monkeypatch, {"web": {"webapp"}})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "big"])
    assert res.exit_code != 0
    assert "ghost" in _text(res)
    assert calls == []


def test_resume_unmappable_label_errors(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "x", ["scratchpad", "ghost"])])  # no mem branch -> fallback
    _patch_projects(monkeypatch, {})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "x"])
    assert res.exit_code != 0
    assert "project manifest" in _text(res)
    assert calls == []


def test_resume_refuses_a_larger_project_that_also_declares_the_repo(monkeypatch):
    """A memory clone moved off `<project>/<slug>` by hand sends resume to the
    label fallback. `ai` also declares pleroma, but a session launched as `ai`
    would hold dewey too — so with `pleroma.yaml` gone, nothing fits and resume
    refuses rather than reopen the session as `ai` and clone dewey into it."""
    _patch_sessions(monkeypatch, [_sess("alice", "rust-fdn", ["scratchpad", "pleroma"],
                                        mem_branch="pleroma/mvp-breakdown")])
    _patch_projects(monkeypatch, {"ai": {"dewey", "pleroma"}})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "rust-fdn"])
    assert res.exit_code != 0
    assert "no project manifest declares exactly its repos (pleroma)" in _text(res)
    assert "declared by ai (dewey, pleroma)" in _text(res)
    assert calls == []


def test_resume_picks_the_one_project_that_declares_exactly_the_session_repos(monkeypatch):
    """pleroma is claimed by two manifests, but only `ai` declares both clones."""
    _patch_sessions(monkeypatch, [_sess("alice", "w", ["scratchpad", "dewey", "pleroma"],
                                        mem_branch="elsewhere")])
    _patch_projects(monkeypatch, {"ai": {"dewey", "pleroma"}, "pleroma": {"pleroma"}})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "w"])
    assert res.exit_code == 0, _text(res)
    assert calls[0] == ("alice", "ai", "w")


def test_resume_refuses_when_two_projects_declare_exactly_the_session_repos(monkeypatch):
    _patch_sessions(monkeypatch, [_sess("alice", "w", ["scratchpad", "pleroma"],
                                        mem_branch="elsewhere")])
    _patch_projects(monkeypatch, {"pleroma": {"pleroma"}, "rust": {"pleroma"}})
    calls = _capture_launch(monkeypatch)
    res = CliRunner().invoke(cli.main, ["resume", "w"])
    assert res.exit_code != 0
    assert "pleroma, rust each declare exactly its repos (pleroma)" in _text(res)
    assert calls == []


# --- _project_repo_labels ---------------------------------------------------

def test_project_repo_labels_maps_each_manifest_to_its_repo_basenames(monkeypatch, tmp_path):
    projects = tmp_path / "config" / "projects"
    projects.mkdir(parents=True)
    (projects / "web.yaml").write_text("name: web\nrepository: github.com/org/webapp/\n")
    (projects / "ai.yaml").write_text(
        "name: ai\nrepos:\n"
        "  - {path: ~/code/ai/dewey, repository: github.com/org/dewey}\n"
        "  - {path: ~/code/ai/webapp, repository: github.com/org/webapp}\n")
    monkeypatch.setenv("KARAKUM_CONFIG_DIR", str(tmp_path / "config"))
    # Keyed by filename stem, not repo basename; a repo two manifests share is in both.
    assert cli._project_repo_labels() == {
        "ai": {"dewey", "webapp"},
        "web": {"webapp"},
    }


def test_project_repo_labels_without_a_projects_dir_is_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("KARAKUM_CONFIG_DIR", str(tmp_path / "config"))
    assert cli._project_repo_labels() == {}
