from __future__ import annotations

import importlib.util
import json
from subprocess import CompletedProcess
import urllib.parse
from pathlib import Path

import pytest

from interface.test_efp_browser import site  # noqa: F401 - real API with a temporary database
from interface.test_efp_api import pdf_metadata


SCRIPT = Path(__file__).resolve().parents[1] / "skills/potato-knowledge-bioinformatics/potato-efp-expression/scripts/query_potato_efp.py"
spec = importlib.util.spec_from_file_location("query_potato_efp", SCRIPT)
skill = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skill)


def test_skill_cli_search_query_and_download(site, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(skill, "API_ROOT", site + "/api/efp")

    def cli(*args):
        code = skill.main(list(args))
        captured = capsys.readouterr()
        return CompletedProcess(args, code, captured.out, captured.err)

    result = cli("source")
    assert result.returncode == 0, result.stderr
    source = json.loads(result.stdout)
    assert source["api_url"] == site + "/api/efp/source"
    assert source["data"]["data"]["scope"] == "tissue"
    result = cli("search", "GeneA")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["data"]["genes"][0]["geneId"] == "GeneA"
    result = cli("query", "GeneA", "--transform", "row_zscore")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)["data"]
    output = tmp_path / "plots with spaces" / "GeneA.pdf"
    result = cli("plot", "GeneA", "--transform", "row_zscore", "--output", str(output))
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["pdf"] == str(output.resolve())
    assert summary["bytes"] == output.stat().st_size
    assert summary["source_url"] == source["api_url"]
    assert urllib.parse.parse_qs(urllib.parse.urlsplit(summary["api_url"]).query) == {
        "gene": ["GeneA"], "transform": ["row_zscore"],
    }
    pdf = output.read_bytes()
    assert pdf_metadata(pdf)["tissueValues"] == data["tissueValues"]
    assert b"/Subtype /Image" not in pdf
    assert cli("plot", "GeneA", "--output", str(output)).returncode == 1
    assert output.read_bytes() == pdf
    absent = tmp_path / "missing.pdf"
    result = cli("plot", "NoSuchGene", "--output", str(absent))
    assert result.returncode == 1 and "HTTP 404" in result.stderr
    assert not absent.exists()


def test_client_rejects_non_pdf_response_before_creating_file(monkeypatch, tmp_path):
    from email.message import Message
    import io

    response = io.BytesIO(b"<html>Login required</html>")
    response.headers = Message()
    response.headers["Content-Type"] = "text/html"
    monkeypatch.setattr(skill.urllib.request, "urlopen", lambda *a, **kw: response)
    output = tmp_path / "bad.pdf"
    args = skill.build_parser().parse_args(["plot", "GeneA", "--output", str(output)])
    with pytest.raises(RuntimeError, match="complete PDF"):
        skill.run(args)
    assert not output.exists()


def test_client_query_url():
    assert skill.API_ROOT == "https://potato-agent.ynnu.edu.cn/api/efp"


def test_preview_proxy_preserves_pdf_and_download_headers(site):
    from fastapi.testclient import TestClient
    from interface.preview_efp import create_preview_app

    with TestClient(create_preview_app(site)) as client:
        source = client.get("/api/efp/source")
        assert source.status_code == 200
        assert source.json()["figure"]["page"] == "/efp"
        response = client.get("/api/efp/export.pdf?gene=GeneA&transform=tpm")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == 'attachment; filename="GeneA_efp_tpm.pdf"'
        assert pdf_metadata(response.content)["geneId"] == "GeneA"
