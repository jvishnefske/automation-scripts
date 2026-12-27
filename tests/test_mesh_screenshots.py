from pathlib import Path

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
