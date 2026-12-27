import sys
import types
from pathlib import Path

import pytest

import mesh_screenshots


def test_mesh_host_is_the_istio_service_host():
    assert mesh_screenshots.mesh_host("talk") == "talk.makeict.svc.cluster.local"


def test_screenshot_is_named_by_service_not_fqdn(tmp_path: Path):
    for service in mesh_screenshots.DEFAULT_SERVICES:
        name = mesh_screenshots.screenshot_path(tmp_path, service).name
        assert name == f"{service}.png"
        assert "makeict.org" not in name
        assert "svc.cluster.local" not in name


def test_host_resolver_rule_maps_mesh_hosts_to_the_ingress_host():
    rule = mesh_screenshots.host_resolver_rule("127.0.0.1:8080")
    assert rule == "MAP *.makeict.svc.cluster.local 127.0.0.1"
    assert "makeict.org" not in rule


def test_service_url_uses_istio_host_and_optional_port():
    assert mesh_screenshots.service_url("talk", "127.0.0.1:8080") == "http://talk.makeict.svc.cluster.local:8080/"
    assert mesh_screenshots.service_url("www", "10.20.0.10:80") == "http://www.makeict.svc.cluster.local/"
    assert mesh_screenshots.service_url("wiki", "10.20.0.10") == "http://wiki.makeict.svc.cluster.local/"


class _FakeResponse:
    def __init__(self, status: int):
        self.status = status


class _FakePage:
    """Records page.goto URLs and writes a PNG of a chosen size per service."""

    def __init__(self, responses: dict[str, _FakeResponse | None], sizes: dict[str, int]):
        self.responses = responses
        self.sizes = sizes
        self.visited: list[str] = []
        self._current = ""

    def goto(self, url, wait_until, timeout):
        assert wait_until == "load"
        assert timeout == 60_000
        self.visited.append(url)
        self._current = url.split("//", 1)[1].split(".", 1)[0]
        return self.responses.get(self._current, _FakeResponse(200))

    def screenshot(self, path, full_page):
        assert full_page is True
        Path(path).write_bytes(b"\x89PNG" + b"\0" * self.sizes.get(self._current, mesh_screenshots.MIN_PNG_BYTES))


class _FakeBrowser:
    def __init__(self, page: _FakePage):
        self.page = page
        self.closed = False
        self.viewport = None

    def new_page(self, viewport):
        self.viewport = viewport
        return self.page

    def close(self):
        self.closed = True


class _FakeChromium:
    def __init__(self, browser: _FakeBrowser):
        self.browser = browser
        self.launch_kwargs = None

    def launch(self, **kwargs):
        self.launch_kwargs = kwargs
        return self.browser


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium):
        self.chromium = chromium

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _install_fake_playwright(monkeypatch, responses=None, sizes=None):
    page = _FakePage(responses or {}, sizes or {})
    browser = _FakeBrowser(page)
    chromium = _FakeChromium(browser)
    module = types.ModuleType("playwright.sync_api")
    module.sync_playwright = lambda: _FakePlaywright(chromium)
    monkeypatch.setitem(sys.modules, "playwright", types.ModuleType("playwright"))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
    monkeypatch.setattr(mesh_screenshots.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.delenv("CHROMIUM_EXECUTABLE", raising=False)
    return page, browser, chromium


def test_find_chromium_prefers_the_environment_variable(monkeypatch):
    monkeypatch.setenv("CHROMIUM_EXECUTABLE", "my-chrome")
    seen = []

    def which(name):
        seen.append(name)
        return "/opt/my-chrome" if name == "my-chrome" else None

    monkeypatch.setattr(mesh_screenshots.shutil, "which", which)
    assert mesh_screenshots._find_chromium() == "/opt/my-chrome"
    assert seen == ["my-chrome"]


def test_find_chromium_falls_back_to_google_chrome(monkeypatch):
    monkeypatch.delenv("CHROMIUM_EXECUTABLE", raising=False)
    monkeypatch.setattr(
        mesh_screenshots.shutil, "which", lambda name: "/usr/bin/google-chrome" if name == "google-chrome" else None
    )
    assert mesh_screenshots._find_chromium() == "/usr/bin/google-chrome"


def test_find_chromium_without_a_browser_raises(monkeypatch):
    monkeypatch.delenv("CHROMIUM_EXECUTABLE", raising=False)
    monkeypatch.setattr(mesh_screenshots.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="no Chromium found"):
        mesh_screenshots._find_chromium()


def test_capture_writes_one_png_per_service_through_the_ingress(monkeypatch, tmp_path: Path):
    page, browser, chromium = _install_fake_playwright(monkeypatch)
    out = tmp_path / "shots"
    written = mesh_screenshots.capture("10.0.0.5:8080", out, ("talk", "www"), "makeict")
    assert written == [out / "talk.png", out / "www.png"]
    assert all(path.is_file() for path in written)
    assert page.visited == [
        "http://talk.makeict.svc.cluster.local:8080/",
        "http://www.makeict.svc.cluster.local:8080/",
    ]
    assert chromium.launch_kwargs["executable_path"] == "/usr/bin/chromium"
    assert chromium.launch_kwargs["headless"] is True
    assert "--host-resolver-rules=MAP *.makeict.svc.cluster.local 10.0.0.5" in chromium.launch_kwargs["args"]
    assert browser.viewport == {"width": 1600, "height": 1000}
    assert browser.closed


@pytest.mark.parametrize(
    ("response", "message"),
    [(None, "www: ingress answered nothing"), (_FakeResponse(503), "www: ingress answered 503")],
)
def test_capture_fails_when_the_ingress_does_not_serve_the_page(monkeypatch, tmp_path: Path, response, message):
    _, browser, _ = _install_fake_playwright(monkeypatch, responses={"www": response})
    with pytest.raises(RuntimeError, match=message):
        mesh_screenshots.capture("127.0.0.1:8080", tmp_path, ("talk", "www"), "makeict")
    assert (tmp_path / "talk.png").is_file()
    assert not (tmp_path / "www.png").exists()
    assert browser.closed


def test_capture_accepts_a_client_error_page(monkeypatch, tmp_path: Path):
    _install_fake_playwright(monkeypatch, responses={"wiki": _FakeResponse(404)})
    assert mesh_screenshots.capture("127.0.0.1", tmp_path, ("wiki",), "makeict") == [tmp_path / "wiki.png"]


def test_capture_rejects_a_suspiciously_small_screenshot(monkeypatch, tmp_path: Path):
    _, browser, _ = _install_fake_playwright(monkeypatch, sizes={"talk": 10})
    with pytest.raises(RuntimeError, match=r"talk: screenshot is suspiciously small \(14 bytes\)"):
        mesh_screenshots.capture("127.0.0.1:8080", tmp_path, ("talk",), "makeict")
    assert browser.closed


def test_main_passes_arguments_to_capture_and_prints_each_file(monkeypatch, tmp_path: Path, capsys):
    calls = []

    def fake_capture(ingress, out_dir, services, namespace):
        calls.append((ingress, out_dir, services, namespace))
        return [out_dir / f"{service}.png" for service in services]

    monkeypatch.setattr(mesh_screenshots, "capture", fake_capture)
    rc = mesh_screenshots.main(["--ingress", "10.1.1.1:30080", "--out", str(tmp_path), "--namespace", "lab", "www"])
    assert rc == 0
    assert calls == [("10.1.1.1:30080", tmp_path, ("www",), "lab")]
    assert capsys.readouterr().out.splitlines() == [str(tmp_path / "www.png")]


def test_main_defaults_to_every_makeict_service(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(mesh_screenshots, "capture", lambda *args: calls.append(args) or [])
    assert mesh_screenshots.main([]) == 0
    assert calls == [("127.0.0.1:8080", Path("output/screenshots"), mesh_screenshots.DEFAULT_SERVICES, "makeict")]
    assert capsys.readouterr().out == ""
