# Experimental Science web search connector (macOS)

This opt-in MCP connector lets Science search DuckDuckGo Lite when a model provider does not support Anthropic's server-side web search. It returns titles, snippets and links, not fetched page contents. This is a separate tool named `science-web-search/search_web`; it does not implement the native `web_search` or `web_fetch` protocol. The search page is not a stable API and may block requests or change markup. The search query is sent to DuckDuckGo; search snippets are untrusted external content.

## Manual setup

The host worker and the MCP server must run as the same OS user and share a directory accessible in the MCP server's Science workspace. Create that directory with mode 0700; set `SCIENCE_WEB_SEARCH_EXCHANGE` to its absolute path for both processes. The directory must be dedicated to this connector. Start the host outside the Science sandbox:

```sh
SCIENCE_WEB_SEARCH_EXCHANGE=/absolute/private/exchange python3 /absolute/path/bridge.py host
```

Add a `science-web-search` server to Science's local MCP configuration, preserving existing servers. Configure command `python3`, arguments `/absolute/path/bridge.py` and `mcp`, and the same `SCIENCE_WEB_SEARCH_EXCHANGE` environment value. The script must also be readable in the sandbox. Reload Science's connectors or restart its backend, then ask it to use `science-web-search/search_web`. The host process needs to stay running; a user-managed service can restart it on login.

The exchange directory holds queries and results briefly; a crash can leave temporary files. Do not use a shared directory or put secrets in search queries. This prototype is not automatically installed by the plugin, does not provide page fetching, and has not been verified on Windows or after a full machine restart.
