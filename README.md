# Smart Search (Full)

**Multi-round web search and research for Dify agents and workflows.**

Most search plugins take a query, call a search API, and hand back ten links. This one
treats search as a process: it plans several angles, runs them, judges what came back,
searches again when results are thin, and reports a structured answer with supporting
and opposing points kept apart. Use it for market research, competitive analysis, fact
checking, or any question whose answer is spread across several sources.

## Features

- **Multi-round**: up to three rounds, re-searching only when the results are judged
  thin. Every round records the queries it used and why it continued or stopped.
- **Balanced output**: supporting, opposing, and neutral points, each with sources,
  plus a confidence level.
- **Six backends with automatic fallback**: DeepSeek Search, Serper, SerpApi, Google
  Programmable Search, Bing, SearXNG. Configure at least one; unset backends are
  skipped at no cost.

## Setup

1. Install the plugin, or add it as a local plugin on a self-hosted Dify.
2. Configure **at least one** search backend in the provider settings. DeepSeek Search
   is the cheapest and has the best Chinese coverage; the full list of backend keys is
   in the provider form.
3. All LLM work (query expansion, scoring, summarization) runs through Dify's **reverse
   invocation** using your workspace models. The plugin holds no LLM API key of its own.

Credential note: SerpApi and Google place their API key in the request URL query
string (that is the vendors' API design), so the key can show up in proxy, gateway or
network-audit logs that record full URLs. For SearXNG, do not embed `user:pass@` in the
base URL; configure authentication on the SearXNG side instead.

## Usage

Add the **Smart Search** tool to an agent or workflow, select a model, and ask a
research-shaped question.

Parameters:

| Name | Type | Required | Default | Description |
|---|---|---|---|---|
| `query` | string | yes | – | The question or topic to research. |
| `model` | model-selector | yes | – | Workspace LLM for expansion, scoring, summarization. |
| `max_rounds` | number | no | 3 | Maximum search rounds (1-10). |
| `fetch_content` | boolean | no | false | Fetch page text from top results, honoring `robots.txt`. |

The tool returns JSON with `search_process`, `supporting`, `opposing`, `neutral_facts`,
`summary` and `confidence`; a downstream node can consume the structured fields, or use
the prose `text` output directly.

## Privacy

The plugin contacts only these destinations:

- The search backends you configured (DeepSeek, Serper, SerpApi, Google, Bing, or your
  own SearXNG instance).
- Result-page URLs, **only when `fetch_content` is enabled**, and only when the target
  site's `robots.txt` allows it.

There is no web scraping of any kind. See [PRIVACY.md](PRIVACY.md) for details.

## Source and license

Source: <https://github.com/Kagurazaka135/dify-smart-search-full> — MIT licensed.

A sibling plugin that reads public result pages directly instead of calling search APIs
is at <https://github.com/Kagurazaka135/smart-search-scraper> (personal/self-hosted use).
