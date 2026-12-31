import zipfile

import pytest

from scripts.amplify_site import package, hosting_config


def test_public_artifact(tmp_path):
    path = tmp_path / "site.zip"
    package(path)
    with zipfile.ZipFile(path) as site:
        assert site.testzip() is None
        assert b"CampusBot" in site.read("index.html")
        assert b"/api/" in site.read("js/app.js")
        assert {"coverage.html", "report.html", "css/style.css"} <= set(site.namelist())
        assert not any(
            name.startswith(".") or name.endswith((".env", ".py", ".db", "-live.json"))
            for name in site.namelist()
        )


def test_same_origin_proxy():
    host = "example.lambda-url.ap-southeast-1.on.aws"
    config = hosting_config(host)
    assert config["cacheConfig"]["type"] == "AMPLIFY_MANAGED"
    assert config["customRules"][0]["target"] == f"https://{host}/api/<*>"
    assert "no-store" in config["customHeaders"]
    with pytest.raises(ValueError):
        hosting_config(host + ".example.org")
