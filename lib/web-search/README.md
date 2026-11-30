# Science 本地联网搜索桥接（实验性，macOS）

当所选模型服务不支持 Anthropic 服务端联网搜索时，可通过本目录下的两个可选脚本接入联网搜索（插件不会自动安装或启用）：

- `bridge.py`：提供名为 `science-web-search/search_web` 的 MCP 搜索工具，仅返回标题、摘要与链接，不抓取网页正文。
- `native_bridge.py`：本地 Anthropic Messages 代理适配器，将 `web_search_20250305` 转换为普通工具调用，查询所选搜索服务后，再以 Science 兼容的 `server_tool_use` / `web_search_tool_result` 块返回。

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

## 选择搜索服务

默认使用 `duckduckgo-lite`。如需使用 302.AI 博查或秘塔搜索，将 `SCIENCE_SEARCH_PROVIDER` 分别设为 `302-bocha` 或 `302-metaso`，并将 `SCIENCE_SEARCH_KEY_FILE` 设为存放 302.AI API 密钥的文件绝对路径。该文件须属于当前用户，权限为 `0600`。搜索请求会发送给所选服务；302.AI 搜索可能产生费用。不认识的服务名称会报错，不会自动切换服务。

## 限制

- 搜索摘要是非可信的第三方内容，会回传给模型服务；DuckDuckGo Lite 网页结构可能变化或限流。
- 不支持网页正文抓取（`web_fetch`）、域名/地区过滤、缓存控制、单次请求超过 3 次搜索，以及原生搜索与客户端工具同时调用（不支持的请求会显式报错）。
- `native_bridge.py` 会缓冲上游响应，并非真流式；其 `encrypted_content` 为本地 Base64 数据，并非 Anthropic 加密内容，引用是普通 URL，不是经过 Anthropic 验证的引用。
- 原生代理只监听本机，模型密钥会发送给配置的上游模型服务；请仅配置可信服务。
- 交换目录会短暂保存查询和结果，异常退出可能留下临时文件。请使用专用私有目录，勿在查询中包含密钥。
- 插件不会自动安装或启用这些脚本；尚未在 Windows 或电脑完整重启后验证。
