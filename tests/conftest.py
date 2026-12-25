import pytest


@pytest.fixture
def git_home(tmp_path, monkeypatch):
    """Point real `git config --global` at a temporary HOME (docs/testing.md §3b).

    Call it with the text of `~/.config/git/local`; `~/.gitconfig` then holds only
    an `[include]` of that file. Call it with None for a HOME with no git config.
    """
    def make(included):
        if included is not None:
            (tmp_path / ".config" / "git").mkdir(parents=True)
            (tmp_path / ".gitconfig").write_text("[include]\n\tpath = ~/.config/git/local\n")
            (tmp_path / ".config" / "git" / "local").write_text(included)
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return make
