from openlive import __version__, config, net, updater
from openlive.updater import latest as real_latest


def test_latest_is_read_from_github_and_cached(monkeypatch):
    monkeypatch.setattr(updater, "latest", real_latest)
    calls = []

    def fetch(url, headers=None, timeout=15):
        calls.append(url)
        return '"""openlive"""\n__version__ = "99.0.1"\n', url
    monkeypatch.setattr(net, "fetch", fetch)
    assert updater.newer() == "99.0.1"
    assert updater.newer() == "99.0.1" and len(calls) == 1  # cached for a few hours
    assert config.read_json(updater.STATE)["version"] == "99.0.1"


def test_no_update_when_same_or_offline(monkeypatch):
    monkeypatch.setattr(updater, "latest", real_latest)
    monkeypatch.setattr(net, "fetch", lambda url, headers=None, timeout=15: (f'__version__ = "{__version__}"', url))
    assert updater.newer(force=True) is None

    def down(*a, **k):
        raise net.NetError("network: down")
    monkeypatch.setattr(net, "fetch", down)
    assert updater.newer(force=True) is None  # the last known version, which is ours


def test_version_order():
    assert updater.parse("0.10.0") > updater.parse("0.9.3") > updater.parse("0.9")


def test_source_installs_only_update_by_hand():
    assert not updater.installed_from_github()  # tests run from an editable checkout
    assert "install." in updater.manual_command()


def test_update_runs_uv_then_restarts(monkeypatch, capsys):
    monkeypatch.setattr(config, "WIN", False)
    monkeypatch.setattr(updater, "uv_path", lambda: "/bin/uv")
    seen, execs = [], []
    monkeypatch.setattr(updater, "run_with_bar", lambda cmd, label, out: seen.append(cmd) or (True, ""))
    monkeypatch.setattr(updater.os, "execv", lambda exe, args: execs.append(args))
    monkeypatch.delenv(updater.UPDATED_ENV, raising=False)
    updater.update_and_restart("9.9.9", ["--lang", "es"])
    assert seen[0][:3] == ["/bin/uv", "tool", "install"] and seen[0][-1].endswith("main.tar.gz")
    assert execs[0][1:] == ["-m", "openlive", "--lang", "es"]
    assert updater.os.environ.pop(updater.UPDATED_ENV) == "9.9.9"


def test_failed_update_does_not_restart(monkeypatch, capsys):
    monkeypatch.setattr(config, "WIN", False)
    monkeypatch.setattr(updater, "run_with_bar", lambda cmd, label, out: (False, "boom"))
    monkeypatch.setattr(updater.os, "execv", lambda *a: (_ for _ in ()).throw(AssertionError("restarted")))
    import sys
    assert updater.update_and_restart("9.9.9", [], out=sys.stdout) == 1
    assert "boom" in capsys.readouterr().out


def test_run_with_bar_hides_output():
    import io
    import sys
    out = io.StringIO()
    ok, log = updater.run_with_bar([sys.executable, "-c", "print('noise')"], "Updating", out, tick=0.01)
    assert ok and "noise" in log and out.getvalue() == "Updating\n"


def test_how_installed_picks_the_update_command(monkeypatch):
    monkeypatch.setattr(updater, "uv_path", lambda: "uv")
    monkeypatch.setattr(updater, "how_installed", lambda: "uv")
    assert updater.can_update() and updater.command() == ["uv", "tool", "upgrade", "openlive"]
    monkeypatch.setattr(updater, "how_installed", lambda: "github")
    assert updater.can_update() and updater.command()[-1].startswith("openlive @ https://github.com/")
    monkeypatch.setattr(updater, "how_installed", lambda: "pipx")
    assert not updater.can_update() and updater.manual_command() == "pipx upgrade openlive"
    monkeypatch.setattr(updater, "how_installed", lambda: "pip")
    assert updater.manual_command() == "pip install --upgrade openlive"


def test_cli_upgrade(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(config, "WIN", False)
    monkeypatch.setattr(updater, "newer", lambda force=False: None)
    assert updater.cli_upgrade(out=sys.stdout) == 0 and "latest" in capsys.readouterr().out
    monkeypatch.setattr(updater, "newer", lambda force=False: "9.9.9")
    monkeypatch.setattr(updater, "how_installed", lambda: "uv")
    monkeypatch.setattr(updater, "uv_path", lambda: "/bin/uv")
    ran = []
    monkeypatch.setattr(updater, "run_with_bar", lambda cmd, label, out: ran.append(cmd) or (True, ""))
    assert updater.cli_upgrade(out=sys.stdout) == 0
    assert ran == [["/bin/uv", "tool", "upgrade", "openlive"]] and "9.9.9 is installed" in capsys.readouterr().out


def test_cli_uninstall_asks_and_can_delete_data(monkeypatch, capsys):
    import sys
    monkeypatch.setattr(config, "WIN", False)
    monkeypatch.setattr(updater, "how_installed", lambda: "uv")
    monkeypatch.setattr(updater, "uv_path", lambda: "/bin/uv")
    ran = []
    monkeypatch.setattr(updater, "run_with_bar", lambda cmd, label, out: ran.append(cmd) or (True, ""))
    assert updater.cli_uninstall(out=sys.stdout, ask=lambda q: "n") == 0 and not ran  # said no
    config.DATA.mkdir(parents=True, exist_ok=True)
    (config.DATA / "channels.json").write_text("{}")
    cfg = config.config_path()
    cfg.write_text("lang = 'es'\n")
    keep = cfg.parent / "other.txt"
    keep.write_text("not openlive's")
    answers = iter(["y", "y"])
    assert updater.cli_uninstall(out=sys.stdout, ask=lambda q: next(answers)) == 0
    assert ran == [["/bin/uv", "tool", "uninstall", "openlive"]] and not config.DATA.exists()
    assert not cfg.exists() and keep.exists()  # only the config file: its folder isn't openlive's own
