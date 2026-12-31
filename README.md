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
- `official`: websites of public authorities ([available countries](https://api.polias.eu/search)). Use it without `web`.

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

Please show the source notice (`meta["notice"]`) with legal results. Where the licence asks for it, `meta["attribution"]`
names author, licence and changes as JSON text. Please show it with the text.

### Options

- `country`: the country to search in. With `"de"`, `"at"` or `"ch"`, pages from the given country are preferred;
  without `country`, Polias searches Germany, Austria and Switzerland. Available countries:
  - web and AI search: `de`, `at`, `ch`, `li`, `nl`, `se`, `dk`, `no`, `fi`, `ee`, `lv`, `lt`, `bg`, `pl`, and `ie` for searches in English
  - news and official sources: see the [documentation](https://api.polias.eu/search)
  - law: `de`, `at`, `ch`, `eu`, `es`, `fr`, `ie`, `nl`

  The code is passed on as it is, so countries added later work without an update. If a country is not available for an
  area, the error message lists the available ones.
- `api_key`: a `Secret`. It defaults to the environment variable `POLIAS_API_KEY`.

Both components support `run_async`.

## License

MIT. Documentation: [api.polias.eu](https://api.polias.eu/) · Questions: hallo@polias.eu
