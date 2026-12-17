# 平台运维准备与交接

## 配置清单

以根目录 deploy.example.json 为结构样例。配置对象均由部署方生成，业务开发者不填写平台参数。以下按样例叶子字段计数，数组按一个字段。只部署登录和手工入口时仅需 identity 八项。

| 责任方 | 字段数 | 内容 |
|---|---:|---|
| 平台运维 | 15 | identity 的 issuer、group、client、reader；runtime.dios 的 url、agent_id、app_id、issuer、audience、kid、authorization_origins；runtime 的 connections_enabled 和 inbox.url；diagnostics.group、employee |
| 应用部署 | 7 | identity.site、secret_file、read_secret_file、dsn_file；runtime.dios 的 app_token_file、private_key_file；runtime.inbox.token_file |
| 业务负责人 | 1 | diagnostics.sample，已授权的测试输入标识 |

共 23 项。外层只设置 WORKBENCH_CONFIG 一个路径，优先于旧环境变量。另可提供 runtime.review_token_hashes（示例工具主体绑定，由网关交付）、runtime.inbox.ca_file（订阅专用 CA）。不用的功能删除对应对象。没有 runtime 时仍可登录和手工核查，删除 diagnostics 后关闭受限自检。旧环境仍可用 WORKBENCH_RUNTIME_CONFIG 和 WORKBENCH_CHECK_GROUP、WORKBENCH_CHECK_EMPLOYEE、WORKBENCH_CHECK_SAMPLE。

## 平台运维五步

1. 创建独立应用组、受限自检组和两个 HQIT 机密客户端。登录采用 OIDC Code + PKCE、client_secret_basic、回调站点源加 /auth/callback。只读客户端只启用 allow_group_read。HQIT 账号 ID 需等于 sub。验证本人和只读账号，禁止共享管理员。
2. 登记应用、ES256 P-256 公钥和 kid，交付专用应用凭据。前台服务按受信 issuer、audience 与 app_id 验证当前主体，授权重定向只列已登记的浏览器源。DiOS 的 url 为 HTTPS 源，应用每轮签名。
3. 登记 No.N1 员工、部门、输入、Skill、MCP 及本人 OAuth，逐项核对 non1.write、non1.dispatch、员工范围与 DiOS 执行授权。受权订阅配置 work_events.apps[app_id] 的 token_file、issuer、kid、public_key_file。DiOS 转交委派可信来源时 intent_id 使用当轮 run_id，subject 为应用 sub。订阅凭据独立且仅可读取及 ACK。
4. 启用受权工作变化与运行核查。inbox.url 必须含 /api/v1，可带 /workforce 前缀，反代转给 No.N1 时去掉该前缀。签名路径固定 /api/v1/...。两个宿主使用不同应用、库、凭据和订阅。给出一项含可重复求助的合成测试工作。
5. 交接应用域名、受权账号领取办法、员工和输入标识、测试范围及各责任人。只交接凭据挂载方式，不在工单发送凭据。测一次撤权、错误签名和读写分离。

## 应用部署四步

1. 提供独立 PostgreSQL 库，允许宿主在自己的 schema 建表。DSN 文件、登录与目录密钥、应用令牌、ES256 私钥、订阅令牌独立只读挂载。应用只绑定一个身份域。禁止将配置文件或密钥放入前端、构建上下文和日志。容器运行 UID 10001。
2. 挂载生成的配置，构建时传 VITE_WORKBENCH_PLATFORM_TABS=1。需要原生入口再传 VITE_WORKBENCH_NATIVE_NON1=1。可用 Dockerfile 构建同一进程镜像。站点根路径反代到应用 8000。仅本机可用回环 HTTP，禁止公网明文。配置受信 TLS 及系统 CA，关闭回调查询串和授权头日志。
3. 同源 /workforce 和 /dios 分别反代至对应站点。保留 Cookie 路径与身份隔离，禁用 SSE 缓冲并给长轮询留出时间。启动后做空库首登、登出、自检和手工保存。检查启动后无浏览器也能收件，关闭页签不能取消工作。
4. 回退时先停带订阅的进程，移除 inbox 后重启。必要时同时去掉 runtime。保留原始 PG 表、待确认事件及提交记录。确认原生手动路径可用，恢复时先查工作和回执。不得重建任务或清零消费位置。
