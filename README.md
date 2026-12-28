# polias-haystack

This package connects Haystack to [Polias](https://api.polias.eu/), a search engine with its own index, hosted in the EU.
Use it in RAG pipelines or with Haystack Agents to search the web, news, official sources and law.

## Installation

```bash
pip install polias-haystack
```

You need a Polias API key. Create an account at [api.polias.eu/account](https://api.polias.eu/account), as a company or as a
private person (private accounts: residents of Germany, Austria or Switzerland, 18 or older, non-commercial use only).
Each month, 1,000 searches are free for companies and 100 for private persons. More is available as packages, see
[pricing](https://api.polias.eu/pricing).

```bash
export POLIAS_API_KEY="pol_..."
```

## Usage

### PoliasWebSearch

```python
from haystack_integrations.components.websearch.polias import PoliasWebSearch

websearch = PoliasWebSearch(top_k=5, areas=["web", "legal"])
result = websearch.run(query="Kündigung Eigenbedarf")
documents = result["documents"]  # snippet as content; title, link, area in meta
links = result["links"]
```

The areas are:
- `web`;
- `news`: articles from the last 30 days;
- `legal`: court decisions and legislation;
- `official`: websites of public authorities in Germany, Austria, Switzerland, the Netherlands, Sweden, Denmark,
  Norway, Finland, Estonia and Latvia, and of the EU. Use it without `web`.

With `web` and other areas, the results are shared: each other area gets `top_k` divided by the number of areas
(rounded down), web gets the rest. `top_k=5` with `["web", "legal"]` gives 3 web and 2 legal results.

### PoliasAISearch

This component returns documents for AI answers. Each document has licence details. Where the licence allows, it holds a
longer excerpt, and for legal results the full text.

```python
from haystack_integrations.components.websearch.polias import PoliasAISearch

search = PoliasAISearch(top_k=3, areas=["web", "legal"])
documents = search.run(query="Mietminderung Schimmel")["documents"]
```

Please show the source notice (`meta["notice"]`) with legal results.

### Options

- `country`: the country whose index is searched. `"de"`, `"at"` and `"ch"` share one index and prefer results from
  the given country; without `country`, Polias searches this index. Available countries:
  - web: `de`, `at`, `ch`, `li`, `nl`, `be`, `se`, `dk`, `no`, `fi`, `ee`, `lv`, and `us` for searches in English.
    `be` uses the Dutch index.
  - news: `de`, `at`, `ch`, `li`, `nl`, `be`, `se`, `dk`, `no`, `fi`, `it`, `pl`, `us`
  - official sources: `de`, `at`, `ch`, `li`, `nl`, `se`, `dk`, `no`, `fi`, `ee`, `lv`
  - AI search: `de`, `at`, `ch`, `li`, `se`, `us`

  The code is passed on as it is, so countries added later work without an update. If a country is not available for an
  area, the error message lists the available ones.
- `api_key`: a `Secret`. It defaults to the environment variable `POLIAS_API_KEY`.

Both components support `run_async`.

## License

MIT. Documentation: [api.polias.eu](https://api.polias.eu/) · Questions: hallo@polias.eu
