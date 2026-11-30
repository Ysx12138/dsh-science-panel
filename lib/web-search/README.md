# Science 本地联网搜索桥接（实验性，macOS）

当所选模型服务不支持 Anthropic 服务端联网搜索时，可通过本目录下的两个可选脚本接入 DuckDuckGo Lite 搜索（插件不会自动安装或启用）：

- `bridge.py`：提供名为 `science-web-search/search_web` 的 MCP 搜索工具，仅返回标题、摘要与链接，不抓取网页正文。
- `native_bridge.py`：本地 Anthropic Messages 代理适配器，将 `web_search_20250305` 转换为普通工具调用，查询 DuckDuckGo Lite 后再以 Science 兼容的 `server_tool_use` / `web_search_tool_result` 块返回。

## 方式一：MCP 工具（`bridge.py`）

1. 创建一个仅当前用户可访问（`0700`）、且位于 Science 工作区可访问范围内的专用目录，并将绝对路径设为 `SCIENCE_WEB_SEARCH_EXCHANGE`。
2. 在 Science 沙箱外启动宿主机进程（需与 MCP 服务使用同一系统用户和环境变量）：
   ```sh
   SCIENCE_WEB_SEARCH_EXCHANGE=/absolute/private/exchange python3 /absolute/path/bridge.py host
   ```
3. 在 Science 本地 MCP 配置中新增 `science-web-search`（保留已有配置）：
   - 命令：`python3`
   - 参数：`["/absolute/path/bridge.py", "mcp"]`
   - 环境变量：`SCIENCE_WEB_SEARCH_EXCHANGE` 与上一步一致（脚本需对沙箱可读）
4. 重新加载 connectors 或重启 Science 后台，即可调用 `science-web-search/search_web`。

## 方式二：原生搜索适配代理（`native_bridge.py`）

需要 Python 3 和同目录的 `bridge.py`。启动前设置环境变量：
- `SCIENCE_WEB_SEARCH_EXCHANGE`（`bridge.py` 所需交换目录）
- `SCIENCE_MODEL_UPSTREAM`（可信的上游模型接口地址）
- `SCIENCE_MODEL_PORT`（可选，监听端口，仅绑定 `localhost`）

## 限制

- 搜索请求会发送至 DuckDuckGo Lite，返回的非可信摘要会回传给模型服务；DuckDuckGo 网页结构随时可能变动或限流。
- 不支持网页正文抓取（`web_fetch`）、域名/地区过滤、缓存控制、单次请求超过 3 次搜索，以及原生搜索与客户端工具同时调用（不支持的请求会显式报错）。
- `native_bridge.py` 会缓冲上游响应，并非真流式；其 `encrypted_content` 为本地 Base64 数据，引用为普通 URL。
- 尚未在 Windows 上验证。
