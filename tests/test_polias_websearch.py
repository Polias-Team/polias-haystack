import json
import os
from unittest.mock import Mock, patch

import pytest
from haystack import Pipeline
from haystack.utils import Secret

from haystack_integrations.components.websearch.polias import (
    PoliasAISearch,
    PoliasError,
    PoliasWebSearch,
)

MOD = "haystack_integrations.components.websearch.polias.polias_websearch"


def _resp(payload):
    r = Mock()
    r.status_code = 200
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


def test_to_from_dict(monkeypatch):
    monkeypatch.setenv("POLIAS_API_KEY", "pol_env")
    c = PoliasWebSearch(top_k=3, areas=["web", "legal"], country="at")
    d = c.to_dict()
    assert d["init_parameters"]["api_key"] == {"type": "env_var", "env_vars": ["POLIAS_API_KEY"], "strict": True}
    assert "pol_env" not in str(d)
    c2 = PoliasWebSearch.from_dict(d)
    assert c2.areas == ["web", "legal"] and c2.country == "at"


def test_pipeline_roundtrip(monkeypatch):
    monkeypatch.setenv("POLIAS_API_KEY", "pol_env")
    p = Pipeline()
    p.add_component("search", PoliasAISearch(areas=["legal"]))
    assert Pipeline.loads(p.dumps()).get_component("search").areas == ["legal"]


@patch(f"{MOD}.request_with_retry")
def test_wrong_key_gives_readable_error(mock_req):
    r = Mock()
    r.status_code = 401
    r.json.return_value = {"error": "API key missing or unknown"}
    mock_req.return_value = r
    with pytest.raises(PoliasError, match="Polias API error 401: API key missing or unknown"):
        PoliasWebSearch(api_key=Secret.from_token("pol_wrong")).run(query="Berlin")


@patch(f"{MOD}.request_with_retry")
def test_web_search(mock_req):
    mock_req.return_value = _resp(
        {
            "result_filter": ["web", "legal"],
            "web": {"results": [{"title": "W", "url": "https://w", "snippet": "s"}]},
            "legal": {"results": [{"title": "L", "url": "https://l", "snippet": "l", "hinweis": "Quelle"}]},
        }
    )
    out = PoliasWebSearch(api_key=Secret.from_token("pol_t"), areas=["web", "legal"]).run("q", top_k=4)
    kwargs = mock_req.call_args.kwargs
    assert kwargs["url"] == "https://api.polias.eu/v1/search"
    assert kwargs["params"] == {"q": "q", "count": 4, "result_filter": "web,recht", "recht_count": 2}
    assert kwargs["headers"]["Authorization"] == "Bearer pol_t"
    assert out["links"] == ["https://w", "https://l"]
    assert [d.meta["area"] for d in out["documents"]] == ["web", "legal"]
    assert out["documents"][1].meta["notice"] == "Quelle"


@pytest.mark.parametrize(
    ("areas", "top_k", "expected"),
    [
        (["web", "legal"], 5, {"recht_count": 2}),
        (["web", "news"], 10, {"news_count": 5}),
        (["web", "news", "legal"], 5, {"news_count": 1, "recht_count": 1}),
        (["legal", "web"], 4, {"recht_count": 2}),
        (["web", "legal"], 1, {}),
        (["news", "legal"], 5, {}),
        (["web"], 5, {}),
        (None, 5, {}),
    ],
)
@patch(f"{MOD}.request_with_retry")
def test_web_search_shares_results_with_web(mock_req, areas, top_k, expected):
    mock_req.return_value = _resp({"result_filter": [], "web": {"results": []}})
    PoliasWebSearch(api_key=Secret.from_token("pol_t"), areas=areas).run("q", top_k=top_k)
    params = mock_req.call_args.kwargs["params"]
    assert {k: v for k, v in params.items() if k in ("recht_count", "news_count")} == expected


@patch(f"{MOD}.request_with_retry")
def test_ai_search_full_text(mock_req):
    mock_req.return_value = _resp({"legal": [{"titel": "U", "url": "https://u", "volltext": "VT", "lizenz": "CC0"}]})
    out = PoliasAISearch(api_key=Secret.from_token("pol_t"), areas=["legal"]).run("q")
    assert mock_req.call_args.kwargs["params"]["scope"] == "legal"
    doc = out["documents"][0]
    assert doc.content == "VT" and doc.meta["full_text"] is True and doc.meta["license"] == "CC0"


@patch(f"{MOD}.request_with_retry")
def test_attribution(mock_req):
    attribution = {"title": "W", "license": "CC BY-SA 4.0", "author": "Änne", "answers": [{"author": "B"}]}
    web = [{"title": "W", "url": "https://w", "excerpt": "e", "attribution": attribution}, {"title": "X", "url": "https://x"}]
    mock_req.return_value = _resp({"web": web})
    docs = PoliasAISearch(api_key=Secret.from_token("pol_t")).run("q")["documents"]
    assert json.loads(docs[0].meta["attribution"]) == attribution and "Änne" in docs[0].meta["attribution"]
    assert "attribution" not in docs[1].meta


@pytest.mark.skipif(not os.environ.get("POLIAS_API_KEY"), reason="needs POLIAS_API_KEY")
@pytest.mark.integration
def test_live():
    out = PoliasWebSearch(top_k=3, areas=["web", "legal"]).run("VIII ZR 15/23")
    assert out["documents"] and out["links"]
    ai = PoliasAISearch(top_k=2, areas=["legal"]).run("Mietminderung Schimmel")
    assert any(d.meta.get("full_text") for d in ai["documents"])


@pytest.mark.skipif(not os.environ.get("POLIAS_API_KEY"), reason="needs POLIAS_API_KEY")
@pytest.mark.integration
async def test_live_async():
    out = await PoliasWebSearch(top_k=2, areas=["news"]).run_async("bundestag")
    assert all(d.meta["area"] == "news" for d in out["documents"])


@pytest.mark.parametrize(
    ("country", "expected"),
    [
        (None, {}),
        ("", {}),
        ("nl", {"country": "NL"}),
        ("LV", {"country": "LV"}),
        ("LT", {"country": "LT"}),
        ("bg", {"country": "BG"}),
        ("PL", {"country": "PL"}),
        ("at", {"country": "AT"}),
        ("ie", {"country": "IE"}),
        ("de, at", {"country": "DE,AT"}),
    ],
)
def test_country_selects_index(country, expected):
    for cls in (PoliasWebSearch, PoliasAISearch):
        params = cls(api_key=Secret.from_token("pol_t"), country=country)._params("q", 3)
        assert {k: v for k, v in params.items() if k in ("country", "land", "lang") and v is not None} == expected



def test_lang_still_works():
    params = PoliasWebSearch(api_key=Secret.from_token("pol_t"), lang="en")._params("q", 3)
    assert params["lang"] == "en"
