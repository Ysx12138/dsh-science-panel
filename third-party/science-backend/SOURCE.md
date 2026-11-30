# DSH Science Backend

基于 CSSwitch（MIT 许可，Copyright (c) 2026 shanjunjie，见 `../CSSwitch-LICENSE`）修改构建，对应源码位于仓库 `backend-source/` 目录。

主要修改：
- 提供私有 stdin/stdout 控制接口；
- 使用 `.dsh-science-backend` 隔离运行状态；
- 禁止自动弹出额外浏览器窗口；
- 移除修改用户默认钥匙串及钥匙串搜索列表的启动命令。

签名状态：本地 ad-hoc 签名，未经 Apple Developer 证书签名。
