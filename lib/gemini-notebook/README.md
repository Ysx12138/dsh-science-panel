# Gemini Notebook MCP 桥接（macOS）

将 Google 官方的 [Gemini Notebook（原 NotebookLM）MCP](https://notebook.googleapis.com/mcp) 接入 DeepSeek Harness（DSH）中的 Claude Science，支持在面板内直接拖拽文件完成图形化授权与托管，并额外提供本地文件直传工具 `upload_file`。

## 面板一键接入（推荐，无需命令行）

1. 在 DSH 打开「Claude Science」（点击「保存并启动」或右上角「跳过」进入主面板）。
2. 点击顶部栏 **`Gemini Notebook`** 按钮：
   - 如果本机已通过 `gcloud` 配置过 Google 凭证，弹窗会自动识别，直接点击 **「一键接入」** 即可。
   - 否则点击弹窗内自带的 3 个直达链接（启用 `notebook.googleapis.com` API、将个人 Gmail 加入测试用户、下载桌面端 `client_secret.json`），把下载的 JSON 文件拖进弹窗并点击 **「授权并连接」**。
3. 在弹出的浏览器中确认授权后，若 Science 正在运行，点弹窗里的 **「重启 Science 立即生效」** 即可。

## 命令行接入（可选）

如果习惯在终端配置，在仓库目录执行：

```sh
python3 lib/gemini-notebook/bridge.py setup --client-id-file ~/Downloads/client_secret.json
```

已有可用 ADC 凭证时直接运行 `python3 lib/gemini-notebook/bridge.py setup`。卸载命令：

```sh
python3 lib/gemini-notebook/bridge.py uninstall
```

## 可用工具

- **官方 MCP 工具（7 个）**：`list_notebooks`、`get_notebook`、`create_notebook`、`update_notebook`、`list_sources`、`get_source`、`create_source`（支持网页 URL、YouTube 链接、纯文本与 Markdown）。
- **扩展上传工具（1 个）**：`upload_file`，直接将本地 PDF、Markdown、TXT、CSV、图片或音频文件（最大 200 MiB）上传至指定笔记本。

## 说明

- 仅用 macOS 自带 `python3`，无需安装 `gcloud` CLI；宿主机后台服务通过 `kqueue` 事件驱动，闲置几乎不占 CPU。
- 凭证与请求头由本机 LaunchAgent（`com.dsh-science-panel.gemini-notebook`）在沙箱外托管并自动刷新 Token。
- 目前 Gemini Notebook API 仅支持个人 Google 账号（需至少登录过一次 [notebook.google.com](https://notebook.google.com)）。
