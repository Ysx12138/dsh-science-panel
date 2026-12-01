# Gemini Notebook MCP 桥接（macOS）

将 Google 官方的 [Gemini Notebook（原 NotebookLM）MCP](https://notebook.googleapis.com/mcp) 接入 DeepSeek Harness（DSH）中的 Claude Science，支持在面板内直接拖拽文件完成图形化授权与托管，并额外提供本地文件直传工具 `upload_file`。

## 新手配置步骤（无需命令行）

> 前置要求：先用你的**个人 Gmail 账号**登录过一次 [notebook.google.com](https://notebook.google.com)（目前官方接口暂不支持 Google Workspace 学校/企业邮箱）。

1. 在 DSH 打开「Claude Science」（点「保存并启动」或右上角「跳过」进入主面板），点击顶部栏 **`Gemini Notebook`** 按钮。
   - 如果本机之前配置过 Google 凭证，弹窗会自动识别，直接点击 **「一键接入」** 即可。
2. 如果是全新电脑，按弹窗内的引导完成一次性 Google Cloud 准备（免费、无需绑定信用卡）：
   1. **新建免费项目**：打开 [projectcreate](https://console.cloud.google.com/projectcreate) 填个名字点创建（若已有项目可直接选用）。
   2. **开启 API**：确认页面顶部选中了该项目，打开 [Gemini Notebook API](https://console.cloud.google.com/apis/library/notebook.googleapis.com) 点蓝色 **启用（Enable）**。
   3. **加入测试名单**：打开 [OAuth 目标对象](https://console.cloud.google.com/auth/audience)，点「开始」并选 **外部（External）** 完成初始化；再在页面下方 **Test users（测试用户）→ + Add users** 中加上你自己的个人 Gmail 并保存（漏掉这一步授权时会报 403）。
   4. **下载钥匙文件**：打开 [创建客户端](https://console.cloud.google.com/auth/clients/create)，类型选 **桌面应用（Desktop app）** → 创建 → 点 **下载 JSON**（`client_secret_*.json`）。
3. 把下载的 `client_secret_*.json` 直接拖进弹窗虚线框，点击 **「授权并连接」**。
   - 浏览器若提示「Google 尚未验证此应用」，点击左下角 **高级 → 转至…（不安全）** 并允许授权即可。
4. 若 Science 正在运行，点弹窗里的 **「重启 Science 立即生效」** 即可开始在对话里调用。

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
