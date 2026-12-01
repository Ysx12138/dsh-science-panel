# Gemini Notebook MCP 桥接（macOS）

将 Google 官方的 [Gemini Notebook（原 NotebookLM）MCP](https://notebook.googleapis.com/mcp) 接入 DeepSeek Harness（DSH）中的 Claude Science，绕过 Science 沙箱的网络代理与 `HOME` 隔离限制，并额外提供本地文件直传工具 `upload_file`。

## 特点

- **零外部依赖**：仅用 macOS 自带 `python3`，无需安装 `gcloud` CLI。
- **自动续期与代理识别**：内置 OAuth2 PKCE 登录、Access Token 自动刷新，以及 macOS 系统 HTTPS/HTTP 代理自动识别。
- **事件驱动零轮询**：宿主机守护进程通过 `kqueue` 监听交换目录，闲置几乎不占 CPU。

## 前置准备（每台新电脑只需一次）

Gemini Notebook API 目前仅支持**个人 Google 账号**（需至少登录过一次 [notebook.google.com](https://notebook.google.com)），且需要自备 Google Cloud 项目与桌面端 OAuth 客户端：

1. 在 Google Cloud Console 选定或新建一个项目，启用 `notebook.googleapis.com` API。
2. 在「Google Auth Platform → 目标对象（Audience）」中将用户类型设为 **外部（External）**，并把你的个人 Gmail 地址加入 **测试用户（Test users）**。
3. 在「客户端（Clients）」中创建一个 **桌面应用（Desktop app）** OAuth 客户端，下载 JSON 文件（如 `~/Downloads/client_secret.json`）。

## 一键接入

确保已在 DSH 中至少启动过一次 Claude Science（生成隔离数据目录），然后在仓库目录执行：

```sh
python3 lib/gemini-notebook/bridge.py setup --client-id-file ~/Downloads/client_secret.json
```

> 如果本机已经通过 `gcloud auth application-default login` 配置过带 `notebook` scope 的 ADC 凭证，直接运行 `python3 lib/gemini-notebook/bridge.py setup` 即可，无需再次登录。

脚本会自动完成：
1. 拉起浏览器完成 Google OAuth 授权并将凭证以 `0600` 权限保存到 `~/.config/dsh-science-panel/gemini-notebook-adc.json`；
2. 自动定位当前 DSH Science 沙箱工作区并创建私有交换目录；
3. 部署稳定脚本副本并注册 LaunchAgent（`com.dsh-science-panel.gemini-notebook`），登录后自动在宿主机运行；
4. 自动备份并合并写入 `~/.dsh-science-backend/sandbox/home/.claude-science/mcp/local-mcp.json`。

如果此时 Claude Science 正在运行，请在 DSH 面板中点击 **「停止 Science → 启动 Science」** 以加载新工具。

## 可用工具

- **官方 MCP 工具（7 个）**：`list_notebooks`、`get_notebook`、`create_notebook`、`update_notebook`、`list_sources`、`get_source`、`create_source`（支持网页 URL、YouTube 链接、纯文本与 Markdown）。
- **扩展上传工具（1 个）**：`upload_file`，直接将本地 PDF、Markdown、TXT、CSV、图片或音频文件（最大 200 MiB）上传至指定笔记本。

## 卸载

```sh
python3 lib/gemini-notebook/bridge.py uninstall
```

该命令会停用 LaunchAgent、清理脚本副本并从 `local-mcp.json` 移除 `gemini-notebook` 条目（不会删除你的 Google 账号云端笔记本或已有本地凭证）。
