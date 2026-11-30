# Experimental Science web search connector (macOS)

This opt-in MCP connector lets Science search DuckDuckGo Lite when a model provider does not support Anthropic's server-side web search. It returns titles, snippets and links, not fetched page contents. This is a separate tool named `science-web-search/search_web`; it does not implement the native `web_search` or `web_fetch` protocol. The search page is not a stable API and may block requests or change markup. The search query is sent to DuckDuckGo; search snippets are untrusted external content.

## Manual setup

The host worker and the MCP server must run as the same OS user and share a directory accessible in the MCP server's Science workspace. Create that directory with mode 0700; set `SCIENCE_WEB_SEARCH_EXCHANGE` to its absolute path for both processes. The directory must be dedicated to this connector. Start the host outside the Science sandbox:

```sh
SCIENCE_WEB_SEARCH_EXCHANGE=/absolute/private/exchange python3 /absolute/path/bridge.py host
```

Add a `science-web-search` server to Science's local MCP configuration, preserving existing servers. Configure command `python3`, arguments `/absolute/path/bridge.py` and `mcp`, and the same `SCIENCE_WEB_SEARCH_EXCHANGE` environment value. The script must also be readable in the sandbox. Reload Science's connectors or restart its backend, then ask it to use `science-web-search/search_web`. The host process needs to stay running; a user-managed service can restart it on login.

The exchange directory holds queries and results briefly; a crash can leave temporary files. Do not use a shared directory or put secrets in search queries. This prototype is not automatically installed by the plugin, does not provide page fetching, and has not been verified on Windows or after a full machine restart.

## Experimental native-search adapter

`native_bridge.py` is a separate, opt-in Anthropic Messages adapter for an upstream that accepts ordinary tool calls but not native server search or streaming. It translates `web_search_20250305` into an internal tool call, searches the selected provider, sends the results back to the model, and emits Science-compatible `server_tool_use` and `web_search_tool_result` blocks. It buffers upstream responses; it is not true streaming. Search terms are sent to the selected search provider and search snippets to the configured model provider. The `encrypted_content` field contains adapter-local base64 data, **not encrypted Anthropic content**. Citations are ordinary URLs, not Anthropic-authenticated citation objects.

This is not a complete Anthropic implementation: native web fetch, domain/location filters, cache controls, simultaneous native search and client-tool calls, and searches beyond three per request are unsupported. Unsupported filters and simultaneous calls fail explicitly. It requires Python 3 and the adjacent `bridge.py`; set `SCIENCE_WEB_SEARCH_EXCHANGE` (required by that module), `SCIENCE_MODEL_UPSTREAM`, and optionally `SCIENCE_MODEL_PORT` before running. Bind only to localhost and use only with an upstream you trust with the supplied model credential. It is not automatically enabled or installed by the plugin. The DuckDuckGo HTML page is not a stable API; live testing showed both successful results and unparseable responses.


### Search provider selection

Set `SCIENCE_SEARCH_PROVIDER=302-bocha` (or `302-metaso`) and `SCIENCE_SEARCH_KEY_FILE` to an absolute, owner-only (0600) UTF-8 file containing a 302.AI API key to use the 302.AI Bocha or Metaso search endpoint instead of DuckDuckGo Lite. The query is sent to 302.AI / Metaso and the returned snippets are sent to the model provider; searches may incur 302.AI charges. The default remains `duckduckgo-lite` for existing setups. An unknown provider fails rather than silently changing destination.
