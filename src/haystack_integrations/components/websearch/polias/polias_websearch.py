# SPDX-FileCopyrightText: 2026-present Polias <hallo@polias.eu>
#
# SPDX-License-Identifier: MIT

import json
from typing import Any

import httpx
from haystack import Document, component, default_from_dict, default_to_dict, logging
from haystack.utils import Secret, deserialize_secrets_inplace
from haystack.utils.requests_utils import async_request_with_retry, request_with_retry

logger = logging.getLogger(__name__)

POLIAS_API_URL = "https://api.polias.eu/v1"

_AREA_PARAM = {"legal": "recht", "official": "amtlich"}
_AREA_NAME = {"recht": "legal", "amtlich": "official"}
_COUNT_PARAM = {"recht": "recht_count", "news": "news_count"}


class PoliasError(Exception):
    """Raised when the Polias API answers with an error (wrong key, no credit, bad request ...)."""


def _raise_for_status(response: Any) -> None:
    """Turns an HTTP error into a readable message, like "Polias API error 401: API key missing or unknown"."""
    if response.status_code < 400:
        return
    try:
        message = response.json().get("error") or response.text
    except ValueError:
        message = response.text
    raise PoliasError(f"Polias API error {response.status_code}: {message}")


def _country_params(country: str | None) -> dict[str, str]:
    """
    Turn a country code into API parameters.

    `country` is the country to search in. For Germany, Austria and Switzerland, pages from it are preferred.
    """
    codes = [c.strip().upper() for c in (country or "").split(",") if c.strip()]
    if not codes:
        return {}
    return {"country": ",".join(codes)}


def _clean(meta: dict[str, Any]) -> dict[str, Any]:
    return {key: val for key, val in meta.items() if val not in (None, "")}


def _area_counts(areas: list[str], count: int | None) -> dict[str, int]:
    """
    Share the results between web and the other areas.

    Without explicit shares, the API adds news and legal results to a web search only when they match the query
    well. Each other area gets count // len(areas) results, web gets the rest.
    """
    others = [a for a in areas if a in _COUNT_PARAM]
    if "web" not in areas or not others or not count:
        return {}
    share = count // len(areas)
    if share < 1:
        return {}
    return dict.fromkeys((_COUNT_PARAM[a] for a in others), share)


class _PoliasBase:
    def __init__(
        self,
        api_key: Secret,
        top_k: int | None,
        areas: list[str] | None,
        lang: str | None,
        country: str | None,
        timeout: int,
        max_retries: int,
    ) -> None:
        self.api_key = api_key
        self.top_k = top_k
        self.areas = areas
        self.lang = lang
        self.country = country
        self.timeout = timeout
        self.max_retries = max_retries

    def to_dict(self) -> dict[str, Any]:
        """
        Serializes the component to a dictionary.

        :returns: Dictionary with serialized data.
        """
        return default_to_dict(
            self,
            api_key=self.api_key.to_dict(),
            top_k=self.top_k,
            areas=self.areas,
            lang=self.lang,
            country=self.country,
            timeout=self.timeout,
            max_retries=self.max_retries,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Any:
        """
        Deserializes the component from a dictionary.

        :param data: Dictionary to deserialize from.
        :returns: Deserialized component.
        """
        deserialize_secrets_inplace(data["init_parameters"], keys=["api_key"])
        return default_from_dict(cls, data)

    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json", "Authorization": f"Bearer {self.api_key.resolve_value() or ''}"}

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = request_with_retry(
                attempts=self.max_retries,
                method="GET",
                url=POLIAS_API_URL + path,
                params={k: v for k, v in params.items() if v not in (None, "")},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except httpx.HTTPStatusError as error:
            _raise_for_status(error.response)
            raise
        _raise_for_status(response)
        return response.json()

    async def _get_async(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await async_request_with_retry(
                attempts=self.max_retries,
                method="GET",
                url=POLIAS_API_URL + path,
                params={k: v for k, v in params.items() if v not in (None, "")},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except httpx.HTTPStatusError as error:
            _raise_for_status(error.response)
            raise
        _raise_for_status(response)
        return response.json()


@component
class PoliasWebSearch(_PoliasBase):
    """
    Searches the web, news, official sources and law with Polias and returns the results as Haystack Documents.

    Polias is a search engine with its own index, hosted in the EU. You need an API key from
    [api.polias.eu/account](https://api.polias.eu/account).

    ### Usage example

    ```python
    from haystack.utils import Secret
    from haystack_integrations.components.websearch.polias import PoliasWebSearch

    websearch = PoliasWebSearch(api_key=Secret.from_env_var("POLIAS_API_KEY"), top_k=5, areas=["web", "legal"])
    result = websearch.run(query="Kündigung Eigenbedarf")
    documents = result["documents"]
    links = result["links"]
    ```
    """

    def __init__(
        self,
        api_key: Secret = Secret.from_env_var("POLIAS_API_KEY"),
        top_k: int | None = 10,
        areas: list[str] | None = None,
        lang: str | None = None,
        country: str | None = None,
        timeout: int = 20,
        max_retries: int = 3,
    ) -> None:
        """
        Initialize the PoliasWebSearch component.

        :param api_key: Polias API key. Defaults to the `POLIAS_API_KEY` environment variable.
        :param top_k: Maximum number of results (1–10).
        :param areas: Areas to search: `"web"`, `"news"` (last 30 days), `"legal"` (court decisions and legislation)
            and `"official"` (websites of public authorities; not together with `"web"`). Defaults to web search.
            With `"web"` and other areas, the results are shared: each other area gets `top_k` divided by the number
            of areas (rounded down), web gets the rest; `top_k=5` with `["web", "legal"]` gives 3 web and 2 legal
            results.
        :param lang: Older option that still works (`"de"` or `"en"`). If both are given, `country` is used.
        :param country: Search in a country: `"de"`, `"at"`, `"ch"` (pages from the given country are
            preferred), `"nl"`, `"se"`, `"dk"`, `"no"`, `"fi"`, `"ee"`, `"lv"`, `"lt"`, `"bg"`,
            `"pl"` or `"ie"`.
        :param timeout: Timeout in seconds for the HTTP request.
        :param max_retries: Maximum number of retry attempts on transient failures.
        """
        _PoliasBase.__init__(self, api_key, top_k, areas, lang, country, timeout, max_retries)

    def _params(self, query: str, top_k: int | None) -> dict[str, Any]:
        count = top_k if top_k is not None else self.top_k
        areas = [_AREA_PARAM.get(a, a) for a in (self.areas or [])]
        return {
            "q": query,
            "count": count,
            "result_filter": ",".join(areas),
            "lang": self.lang,
            **_country_params(self.country),
            **_area_counts(areas, count),
        }

    @component.output_types(documents=list[Document], links=list[str])
    def run(self, query: str, top_k: int | None = None) -> dict[str, Any]:
        """
        Search with Polias and return the results as Documents.

        :param query: Search query, up to 200 characters.
        :param top_k: Optional per-run override of the maximum number of results.
        :returns: A dictionary with:
            - `documents`: List of Documents with the snippet as content.
            - `links`: List of URLs from the search results.
        """
        return self._parse(self._get("/search", self._params(query, top_k)))

    @component.output_types(documents=list[Document], links=list[str])
    async def run_async(self, query: str, top_k: int | None = None) -> dict[str, Any]:
        """
        Asynchronously search with Polias and return the results as Documents.

        :param query: Search query, up to 200 characters.
        :param top_k: Optional per-run override of the maximum number of results.
        :returns: A dictionary with `documents` and `links`.
        """
        return self._parse(await self._get_async("/search", self._params(query, top_k)))

    @staticmethod
    def _parse(data: dict[str, Any]) -> dict[str, Any]:
        if "results" in data:
            blocks = {"web": data["results"]}
        else:
            blocks = {a: data.get(a, {}).get("results", []) for a in data.get("result_filter", [])}
        documents: list[Document] = []
        links: list[str] = []
        for area, results in blocks.items():
            for r in results:
                url = r.get("url", "")
                documents.append(
                    Document(
                        content=r.get("snippet", ""),
                        meta=_clean(
                            {
                                "title": r.get("title"),
                                "link": url,
                                "area": _AREA_NAME.get(area, area),
                                "published": r.get("page_age"),
                                "notice": r.get("hinweis"),
                            }
                        ),
                    )
                )
                if url:
                    links.append(url)
        return {"documents": documents, "links": links}


@component
class PoliasAISearch(_PoliasBase):
    """
    Searches with Polias for use in AI answers.

    Each result carries licence details and, where the licence allows, a longer excerpt. Legal results include the
    full text where the licence allows it.

    ### Usage example

    ```python
    from haystack_integrations.components.websearch.polias import PoliasAISearch

    search = PoliasAISearch(top_k=3, areas=["web", "legal"])
    documents = search.run(query="Mietminderung Schimmel")["documents"]
    ```
    """

    def __init__(
        self,
        api_key: Secret = Secret.from_env_var("POLIAS_API_KEY"),
        top_k: int | None = 5,
        areas: list[str] | None = None,
        lang: str | None = None,
        country: str | None = None,
        timeout: int = 30,
        max_retries: int = 3,
    ) -> None:
        """
        Initialize the PoliasAISearch component.

        :param api_key: Polias API key. Defaults to the `POLIAS_API_KEY` environment variable.
        :param top_k: Maximum number of results per area (1–10).
        :param areas: Areas: `"web"`, `"news"` and `"legal"`. Defaults to web and news.
        :param lang: Older option that still works (`"de"` or `"en"`). If both are given, `country` is used.
        :param country: Search in a country: `"de"`, `"at"`, `"ch"` (pages from the given country are
            preferred), `"nl"`, `"se"`, `"dk"`, `"no"`, `"fi"`, `"ee"`, `"lv"`, `"lt"`, `"bg"`,
            `"pl"` or `"ie"`.
        :param timeout: Timeout in seconds for the HTTP request.
        :param max_retries: Maximum number of retry attempts on transient failures.
        """
        _PoliasBase.__init__(self, api_key, top_k, areas, lang, country, timeout, max_retries)

    def _params(self, query: str, top_k: int | None) -> dict[str, Any]:
        return {
            "q": query,
            "count": top_k if top_k is not None else self.top_k,
            "scope": ",".join(self.areas or []),
            "lang": self.lang,
            **_country_params(self.country),
        }

    @component.output_types(documents=list[Document], links=list[str])
    def run(self, query: str, top_k: int | None = None) -> dict[str, Any]:
        """
        Search with Polias and return Documents for AI answers.

        :param query: Search query, up to 200 characters.
        :param top_k: Optional per-run override of the maximum number of results per area.
        :returns: A dictionary with `documents` (excerpt or full text as content) and `links`.
        """
        return self._parse(self._get("/ki", self._params(query, top_k)))

    @component.output_types(documents=list[Document], links=list[str])
    async def run_async(self, query: str, top_k: int | None = None) -> dict[str, Any]:
        """
        Asynchronously search with Polias and return Documents for AI answers.

        :param query: Search query, up to 200 characters.
        :param top_k: Optional per-run override of the maximum number of results per area.
        :returns: A dictionary with `documents` and `links`.
        """
        return self._parse(await self._get_async("/ki", self._params(query, top_k)))

    @staticmethod
    def _parse(data: dict[str, Any]) -> dict[str, Any]:
        documents: list[Document] = []
        links: list[str] = []
        for area in ("web", "news", "official", "legal"):
            for r in data.get(area) or []:
                url = r.get("url", "")
                attribution = r.get("attribution")
                documents.append(
                    Document(
                        content=r.get("volltext") or r.get("excerpt") or r.get("snippet") or "",
                        meta=_clean(
                            {
                                "title": r.get("title") or r.get("titel"),
                                "link": url,
                                "area": area,
                                "date": r.get("as_of") or r.get("date"),
                                "license": r.get("license") or r.get("lizenz"),
                                # JSON text, because some document stores only take flat metadata
                                "attribution": json.dumps(attribution, ensure_ascii=False) if attribution else None,
                                "notice": r.get("notice") or r.get("hinweis"),
                                "court": r.get("court"),
                                "case_number": r.get("case_number"),
                                "ecli": r.get("ecli"),
                                "full_text": bool(r.get("volltext")),
                            }
                        ),
                    )
                )
                if url:
                    links.append(url)
        return {"documents": documents, "links": links}
