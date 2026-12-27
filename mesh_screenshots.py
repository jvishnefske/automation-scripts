"""Screenshot each makeict service through the mvc Istio ingress, named by Istio service name.

Pages are opened on the in-mesh host ``<service>.<namespace>.svc.cluster.local`` (mapped to the
ingress address), never on the public ``*.makeict.org`` names, and files are named after the
Istio service (``talk.png``, ``www.png``, ``wiki.png``).

    kubectl -n mvc port-forward svc/mvc-ingressgateway 8080:80   # or the mvc NodePort
    python mesh_screenshots.py --ingress 127.0.0.1:8080 --out output/screenshots

Needs Playwright and a system Chromium (``$CHROMIUM_EXECUTABLE`` or ``chromium`` on PATH),
as in minimal-viable-cloud ``harness/observability.py``.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

DEFAULT_SERVICES = ("talk", "www", "wiki")
DEFAULT_NAMESPACE = "makeict"
MIN_PNG_BYTES = 5_000


def mesh_host(service: str, namespace: str = DEFAULT_NAMESPACE) -> str:
    """The Istio service host the ingress routes for ``service``."""
    return f"{service}.{namespace}.svc.cluster.local"


def split_ingress(ingress: str) -> tuple[str, str | None]:
    """Split ``host[:port]`` into ``(host, port)``."""
    if ":" in ingress:
        host, port = ingress.rsplit(":", 1)
        return host, port
    return ingress, None


def service_url(service: str, ingress: str, namespace: str = DEFAULT_NAMESPACE) -> str:
    """HTTP URL targeting the Istio service host (with ingress port if non-80)."""
    _, port = split_ingress(ingress)
    host = mesh_host(service, namespace)
    if port and port != "80":
        return f"http://{host}:{port}/"
    return f"http://{host}/"


def screenshot_path(out_dir: Path, service: str) -> Path:
    """``<out_dir>/<service>.png``: named by service, never by a public FQDN."""
    return out_dir / f"{service}.png"


def host_resolver_rule(ingress: str, namespace: str = DEFAULT_NAMESPACE) -> str:
    """Chromium rule sending every in-mesh service host to the ingress IP/hostname."""
    host, _ = split_ingress(ingress)
    return f"MAP *.{namespace}.svc.cluster.local {host}"


def _find_chromium() -> str:
    for candidate in (os.environ.get("CHROMIUM_EXECUTABLE"), "chromium", "google-chrome"):
        if candidate and (path := shutil.which(candidate)):
            return path
    raise RuntimeError("no Chromium found: set CHROMIUM_EXECUTABLE or install chromium")


def capture(ingress: str, out_dir: Path, services: tuple[str, ...], namespace: str) -> list[Path]:
    from playwright.sync_api import sync_playwright  # lazy: only needed when capturing

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    resolver_arg = f"--host-resolver-rules={host_resolver_rule(ingress, namespace)}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=_find_chromium(),
            headless=True,
            args=["--disable-gpu", "--disable-dev-shm-usage", resolver_arg],
        )
        try:
            page = browser.new_page(viewport={"width": 1600, "height": 1000})
            for service in services:
                url = service_url(service, ingress, namespace)
                response = page.goto(url, wait_until="load", timeout=60_000)
                if response is None or response.status >= 500:
                    status = response.status if response else "nothing"
                    raise RuntimeError(f"{service}: ingress answered {status}")
                path = screenshot_path(out_dir, service)
                page.screenshot(path=str(path), full_page=True)
                if path.stat().st_size < MIN_PNG_BYTES:
                    size = path.stat().st_size
                    raise RuntimeError(f"{service}: screenshot is suspiciously small ({size} bytes)")
                written.append(path)
        finally:
            browser.close()
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--ingress",
        default="127.0.0.1:8080",
        help="ingress gateway host:port (default %(default)s)",
    )
    parser.add_argument("--out", type=Path, default=Path("output/screenshots"))
    parser.add_argument("--namespace", default=DEFAULT_NAMESPACE)
    parser.add_argument("services", nargs="*", default=list(DEFAULT_SERVICES))
    args = parser.parse_args(argv)
    for path in capture(args.ingress, args.out, tuple(args.services), args.namespace):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
