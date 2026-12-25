"""Tests for the docker-arg builders in cli.py — git identity/signing and
terminal forwarding. These guard regressions we've actually hit (the +agent
email subaddress order, SSH-signing gating)."""
from types import SimpleNamespace

import pytest

from karakum import cli, manifest


def _fake_git_config(values: dict):
    """Fake subprocess.run that answers `git config --global ... <key>` from `values`.

    A key absent from `values` returns exit code 1 (git's "unset" behavior)."""
    def run(cmd, **kw):
        assert cmd[:3] == ["git", "config", "--global"], cmd
        assert "--includes" in cmd, cmd
        key = cmd[-1]
        val = values.get(key)
        return SimpleNamespace(
            returncode=0 if val is not None else 1,
            stdout=(val + "\n") if val is not None else "",
            stderr="",
        )
    return run


def _env(args):
    """Turn ["-e", "K=V", "-e", "K2=V2", ...] into {"K": "V", ...}."""
    return dict(a.split("=", 1) for a in args if a != "-e")


# --- _git_identity_args ----------------------------------------------------

def test_identity_email_is_user_plus_agent_in_local_part(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config({"user.email": "dev@example.com"}))
    env = _env(cli._git_identity_args("alice"))
    # +agent goes in the local part, NOT in front (which would route elsewhere)
    assert env["GIT_AUTHOR_EMAIL"] == "dev+alice@example.com"
    assert env["GIT_COMMITTER_EMAIL"] == "dev+alice@example.com"
    assert env["GIT_AUTHOR_NAME"] == "alice"
    assert env["GIT_COMMITTER_NAME"] == "alice"


def test_identity_email_without_at_falls_back(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config({"user.email": "localonly"}))
    assert _env(cli._git_identity_args("alice"))["GIT_AUTHOR_EMAIL"] == "localonly+alice"


def test_identity_no_email_returns_empty(monkeypatch):
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config({}))
    assert cli._git_identity_args("alice") == []



# --- real git: included files and a broken config ----------------------------

def _git_home(tmp_path, monkeypatch, included: str):
    """A HOME whose ~/.gitconfig holds only an [include] of ~/.config/git/local."""
    (tmp_path / ".config" / "git").mkdir(parents=True)
    (tmp_path / ".gitconfig").write_text("[include]\n\tpath = ~/.config/git/local\n")
    (tmp_path / ".config" / "git" / "local").write_text(included)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)


def test_identity_and_signing_found_in_an_included_file(tmp_path, monkeypatch):
    _git_home(tmp_path, monkeypatch,
              "[user]\n\temail = dev@example.com\n\tsigningkey = ssh-ed25519 AAAA\n"
              "[commit]\n\tgpgsign = true\n[gpg]\n\tformat = ssh\n")

    assert _env(cli._git_identity_args("alice"))["GIT_AUTHOR_EMAIL"] == "dev+alice@example.com"
    assert _env(cli._git_signing_args())["GIT_CONFIG_VALUE_2"] == "ssh-ed25519 AAAA"


def test_a_broken_included_file_warns_with_gits_own_error(tmp_path, monkeypatch, capsys):
    """git exits 128 here, not 1 — reading that as "unset" would drop the identity
    and signing without a word."""
    _git_home(tmp_path, monkeypatch, "this is not a config line\n")

    assert cli._git_identity_args("alice") == []
    assert cli._git_signing_args() == []
    err = capsys.readouterr().err
    assert "no commit identity" in err and "won't be signed" in err
    assert "bad config line 1" in err


# --- _git_signing_args -----------------------------------------------------

def test_signing_ssh_emits_config(monkeypatch):
    cfg = {"commit.gpgsign": "true", "gpg.format": "ssh", "user.signingkey": "ssh-ed25519 AAAA"}
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config(cfg))
    env = _env(cli._git_signing_args())
    assert env["GIT_CONFIG_COUNT"] == "3"
    pairs = {env[f"GIT_CONFIG_KEY_{i}"]: env[f"GIT_CONFIG_VALUE_{i}"] for i in range(3)}
    assert pairs == {"commit.gpgsign": "true", "gpg.format": "ssh", "user.signingkey": "ssh-ed25519 AAAA"}
    # the host-only signer program is deliberately NOT propagated
    assert "gpg.ssh.program" not in pairs.values()


def test_signing_skipped_when_format_not_ssh(monkeypatch):
    cfg = {"commit.gpgsign": "true", "gpg.format": "openpgp", "user.signingkey": "X"}
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config(cfg))
    assert cli._git_signing_args() == []


def test_signing_skipped_when_disabled(monkeypatch):
    cfg = {"commit.gpgsign": "false", "gpg.format": "ssh", "user.signingkey": "X"}
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config(cfg))
    assert cli._git_signing_args() == []


def test_signing_skipped_when_no_key(monkeypatch):
    cfg = {"commit.gpgsign": "true", "gpg.format": "ssh"}
    monkeypatch.setattr(cli.subprocess, "run", _fake_git_config(cfg))
    assert cli._git_signing_args() == []


# --- _terminal_args --------------------------------------------------------

def test_terminal_forwards_host_term(monkeypatch):
    monkeypatch.setenv("TERM", "tmux-256color")
    env = _env(cli._terminal_args())
    assert env["TERM"] == "tmux-256color"
    assert env["COLORTERM"] == "truecolor"


def test_terminal_falls_back_when_term_unset(monkeypatch):
    monkeypatch.delenv("TERM", raising=False)
    env = _env(cli._terminal_args())
    assert env["TERM"] == "xterm-256color"
    assert env["COLORTERM"] == "truecolor"


# --- _gh_env ---------------------------------------------------------------

def test_gh_env_inherits_ambient_token(monkeypatch):
    """Ambient GH_TOKEN present → inherit it (return None, no secret resolution)."""
    monkeypatch.setenv("GH_TOKEN", "ambient-tok")
    monkeypatch.setattr(cli.ksecrets, "load", lambda: (_ for _ in ()).throw(AssertionError("should not resolve")))
    assert cli._gh_env() is None


def test_gh_env_resolves_token_from_secrets(monkeypatch):
    """No ambient token → resolve from secrets.yaml and inject GH_TOKEN into a full env copy."""
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("PATH", "/usr/bin")  # ensure the ambient env is carried through
    monkeypatch.setattr(cli.ksecrets, "load", lambda: ({"GH_TOKEN": "resolved-tok"}, []))
    env = cli._gh_env()
    assert env["GH_TOKEN"] == "resolved-tok"
    assert env["PATH"] == "/usr/bin"  # not a bare {GH_TOKEN:…} dict — gh still needs PATH etc.


def test_gh_env_degrades_when_resolution_fails(monkeypatch):
    """Secret resolution SystemExit (op not signed in, bad ref) → None, lookup degrades to "?"."""
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(cli.ksecrets, "load", lambda: (_ for _ in ()).throw(SystemExit(2)))
    assert cli._gh_env() is None


def test_gh_env_none_when_secrets_have_no_token(monkeypatch):
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(cli.ksecrets, "load", lambda: ({}, []))
    assert cli._gh_env() is None


# --- manifest.project_repos -------------------------------------------------

def test_project_repos_shorthand_is_one_repo():
    """The single-repo spelling is shorthand for a one-entry `repos:`."""
    out = manifest.project_repos({"name": "x", "path": "~/a", "repository": "github.com/o/a"})
    assert out == [{"path": "~/a", "repository": "github.com/o/a", "clean": None}]


def test_project_repos_list_keeps_order_and_per_repo_clean():
    out = manifest.project_repos({"name": "platform", "repos": [
        {"path": "~/a", "repository": "github.com/o/a"},
        {"path": "~/b", "repository": "github.com/o/b", "clean": ["cargo clean"]},
    ]})
    assert [r["path"] for r in out] == ["~/a", "~/b"]
    assert out[1]["clean"] == ["cargo clean"]


def test_project_repos_rejects_both_spellings():
    """Merging them would mean guessing which wins; a half-finished edit should say so."""
    with pytest.raises(SystemExit):
        manifest.project_repos({"path": "~/a", "repos": [{"path": "~/b"}]}, "x")


def test_project_repos_rejects_empty_and_non_list():
    with pytest.raises(SystemExit):
        manifest.project_repos({"repos": []}, "x")
    with pytest.raises(SystemExit):
        manifest.project_repos({"repos": "~/a"}, "x")
    with pytest.raises(SystemExit):
        manifest.project_repos({"repos": ["~/a"]}, "x")


def test_project_repos_normalizes_shape_only():
    """Missing fields come back as None — `resume` and the clean map read every
    manifest on the host and must not die on an incomplete one."""
    assert manifest.project_repos({"name": "x", "clean": "make clean"}) == [
        {"path": None, "repository": None, "clean": "make clean"}]


# --- `karakum projects` listing --------------------------------------------

def test_projects_lists_one_row_per_repo(monkeypatch, tmp_path):
    """A multi-repo project must not list with empty path/repository columns."""
    from click.testing import CliRunner
    pdir = tmp_path / "config" / "projects"
    pdir.mkdir(parents=True)
    (pdir / "web.yaml").write_text("name: web\npath: ~/code/web\nrepository: github.com/o/web\n")
    (pdir / "platform.yaml").write_text(
        "name: platform\nrepos:\n"
        "  - {path: ~/code/dewey, repository: github.com/o/dewey}\n"
        "  - {path: ~/code/mundaneum, repository: github.com/o/mundaneum}\n")
    monkeypatch.setenv("KARAKUM_CONFIG_DIR", str(tmp_path / "config"))

    res = CliRunner().invoke(cli.main, ["projects", "--plain"])
    assert res.exit_code == 0, res.output
    rows = [l.split("\t") for l in res.output.strip().splitlines()]
    assert rows == [
        ["platform", "~/code/dewey", "github.com/o/dewey"],
        ["platform", "~/code/mundaneum", "github.com/o/mundaneum"],
        ["web", "~/code/web", "github.com/o/web"],
    ]
