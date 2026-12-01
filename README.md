# Claude Science 中文面板 for DeepSeek Harness

在 DeepSeek Harness（DSH）中直接打开并使用 Claude Science，提供中文界面、托管运行环境、模型服务配置和产物下载，无需单独安装 CSSwitch。

支持 Apple Silicon Mac，并提供 Windows 11 x64 预览支持。

## 开始使用

1. 安装并打开 DeepSeek Harness（需要 `>=0.2.1-rc.5 <0.3.0`）。
2. 在 DSH 中进入「插件」→「添加插件」→「安装第三方插件」，输入本仓库地址：
   `https://github.com/Ysx12138/dsh-science-panel`
3. 在左侧打开「Claude Science」，填写支持 Anthropic Messages 接口的模型服务地址、模型名称与 API Key（或选择 OpenCode / Anthropic 预设），点击「保存并启动」。
   - 如果本机已有运行中的 Science 实例，可点击右上角「跳过」直接连接。
4. 首次启动会自动查找已有缓存，未找到时将通过当前网络或系统代理下载并校验官方 Claude Science（下载期间请保持 DSH 打开）。

> 切换到不同服务地址时需要重新填写 API Key。Key 仅保存在本机当前用户可读的配置文件中。

macOS 用户可在克隆目录运行 `./scripts/check-prerequisites.sh` 检查环境是否就绪。

## 功能说明

- **界面汉化**：内置中文词典覆盖常见导航、按钮与状态提示，仅作用于显示层，不修改代码、输入区或原始对话数据。
- **中文输出偏好**：在保留原系统指令的前提下，为模型追加简体中文回复偏好（用户指定其他语言时优先遵循用户要求）。
- **独立运行与下载**：Science 运行在 DSH 独立数据目录内；产物文件下载到系统「下载」文件夹，同名自动编号。
- **实验性联网搜索**：`lib/web-search/` 提供可选的本地 DuckDuckGo 搜索桥接，需手动配置，详见 [lib/web-search/README.md](lib/web-search/README.md)。
- **Gemini Notebook MCP**：点击主面板顶部「Gemini Notebook」即可通过界面一键接入 Google Gemini Notebook（NotebookLM），支持 URL 归档与本地 PDF/Markdown 直传，详见 [lib/gemini-notebook/README.md](lib/gemini-notebook/README.md)。

## 当前限制

- **接口协议**：仅支持 Anthropic Messages 兼容接口（例如 OpenCode 预设使用其 Anthropic 兼容模型 `qwen3.8-flash`）。
- **平台支持**：macOS 仅支持 Apple Silicon（不支持 Intel Mac）；Windows 11 x64 为预览支持，尚未在实际 DSH 窗口内完成全流程验收，且暂不支持 CSSwitch 外部技能安装桥接。
- **验证范围**：尚未完成全新 macOS 环境的完整安装到真实模型回复端到端验证；OpenCode / Anthropic 官方预设尚未通过真实 Key 实测（OpenCode 侧可能触发 Cloudflare 403）。
- **签名状态**：内置后台为本地临时签名，未经过 Apple Developer 公证，首次运行可能受 macOS 安全限制。

## 开发与许可

- 运行测试：`npm test`
- 目录说明：`backend-source/` 为修改后的 CSSwitch 后台源码，`third-party/` 为预构建二进制与第三方许可清单。
- 许可协议：本项目及上游 CSSwitch 均采用 MIT 许可；本插件为社区项目，与 Anthropic、DeepSeek、OpenCode、CSSwitch 无官方关联。
