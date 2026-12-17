# Agent Workbench · S2 新应用模板

新应用从 [开发者快速开始](docs/quickstart.md) 进入。使用交付方提供的单文件安装包及 WORKBENCH_CONFIG，参见 [平台运维交接](docs/operations.md)、[MCP 和 Skill](docs/tools.md)、[只读自检](docs/troubleshooting.md)。订阅读取和本人回复共用应用进程。原有环境变量模式仍可用。

交付方在已审阅的提交上执行 `python scripts/package.py /path/to/agent-workbench.pyz`。制品只从 HEAD 提取白名单文件，不包含本地未提交修订、测试及私有配置。以下为旧环境兼容部署和源码仓回归说明。

这是可以从空数据库启动的 React、FastAPI 和 PostgreSQL 项目。人类用户通过 HQIT 登录。模板包含当前用户接口和一个默认拒绝的业务操作示例。进入 /example 可手工保存和读取核查单。启用助手后可引用自己的单据，在同一工作台查看回复。

## 从空项目开始

平台管理员创建独立的应用组，并登记两个机密客户端。OIDC 客户端使用 client_secret_basic，回调地址必须是本应用源地址加 /auth/callback。另一个客户端只开启 allow_group_read，关闭账号管理。部署者将两份凭据及数据库连接分别挂载为后端进程可读的文件。启用 HTTPS，只有本机联调允许回环 HTTP。源地址不带路径前缀。

| 后端环境变量 | 值或用途 |
|---|---|
| APP_ORIGIN | 浏览器访问的应用源，例如 https://app.example.org |
| HQIT_ISSUER | 已登记的唯一受信 HQIT 站点 |
| APP_GROUP_ID | 本应用授权组的稳定 ID，使用目录实际返回值 |
| OIDC_CLIENT_ID、OIDC_SECRET_FILE | 登录客户端及对应密钥的文件路径 |
| SCIM_CLIENT_ID、SCIM_SECRET_FILE | 独立只读客户端及对应密钥的文件路径 |
| DATABASE_URL_FILE | UTF-8 文件，内容为仅连接本应用空库的 PostgreSQL DSN |

机器凭据由部署系统注入。不要向浏览器、源码或截图写入凭据。使用独立数据库，启动进程须能在自己的 schema 中建表。生产入口和代理关闭回调查询串日志。示例配置不含管理员、用户映射或默认密码。

使用 Python 3.12 和 Node 24 或 26，在仓库根目录执行以下命令。先由部署环境设置上表参数。

```sh
python -m pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
python -m uvicorn workbench.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

也可用 Dockerfile 构建单个运行镜像。容器以 UID 10001 运行，只给该用户挂载必要的只读配置文件。前端使用相同源的 /api 和 /auth，不需要配置客户端密钥。

## 验证第一个用户

1. 启动后确认 app_user 为空。用 HQIT 管理页建号并分配应用，应用用户数仍为 0。
2. 访问 /workspace。回调通过后在页面查看用户 ID。再用另一窗口登录同一人，两次 ID 相同，app_user 只有 1 行。
3. 点击“检查受限操作”应收到 403。业务开发者可用 FastAPI Depends(current_user) 取得经过服务端验证的用户，再按业务规则验权。数据库只用本地 id 关联业务数据。
4. 移除应用组后在原页面刷新身份。受保护请求被拒，恢复分配后重新登录，用户 ID 保持不变。停用身份同样拒绝。目录不可用时暂停访问，保留用户记录。
5. 退出应用只注销本地会话。若 HQIT 仍有有效会话，下次进入可复用。切换用户要先退出相应的统一身份会话。

后端保留 5 分钟的一次性登录事务及 1 小时的本地会话。每次受保护请求复核 HQIT 账号、应用组以及本次登录的 UserInfo。HQIT 统一注销后，下一次请求返回 401。用户在某一应用内退出时只清理本应用会话并尽力撤销本客户端凭据。当前仅适配 HQIT 的 RS256、单一受众及账号 ID 等于 sub 的部署。使用固定的 HQIT /authorize、/token、/jwks、/scim/v2 路径。首位用户不会自动成为管理员。退出与撤权都不会删除本地业务历史。

## 测试范围

测试只接受库名以 _test 结尾的隔离 PostgreSQL。设置 TEST_DATABASE_URL 后执行以下命令。每项测试随机建独立 schema 并清理。签名、浏览器会话和并发建档测试使用进程内协议替身与真实数据库，不能替代上述真实浏览器联验。

```sh
python -m pip install pytest
python -m pytest -q
```


## S1.2 服务端会话

本地会话表新增 sealed 列。访问和刷新凭据通过 AES-GCM 加密，密钥由随机会话 Cookie 独立派生，绑定本地用户 ID。浏览器只持有 HttpOnly 会话 Cookie。并发续期按会话串行处理。无有效会话时请重新登录，目录或 UserInfo 暂时不可用时返回 503 并保留本地记录。切回页面时复核身份。数据库初始化支持重复执行，原测试会话没有对应凭据时须重新登录。

在隔离环境可用两个应用分别登录同一人。退出其中一个，另一个仍可查询。再从 HQIT 退出，直接请求本应用 /api/me 应为 401。撤销应用组时应为 403。撤权后重复访问不会自动重发业务动作。

## 可选的对话和工具接入

登录后打开 /example 或 /workbench/chat。未设置 WORKBENCH_RUNTIME_CONFIG 时保留手工表单。启用时将该环境变量指向后端只读文件，以下为字段示例。应用管理员登记前台、凭据及用户权限后提供真实值。

```json
{
  "dios": {
    "url": "https://dios.example.org",
    "agent_id": "front",
    "app_id": "example",
    "issuer": "example",
    "audience": "dios",
    "kid": "example-1",
    "app_token_file": "/run/secrets/app_token",
    "private_key_file": "/run/secrets/es256.pem"
  },
  "connections_enabled": false,
  "review_token_hashes": {}
}
```

- url 填站点源。应用密钥只在后端使用。每轮从登录取 sub，对用户、会话和运行签 ES256。一个应用库绑定一个固定发行方，切换身份域须分库。保持 Runtime、会话表与站点源一致。反代关闭 SSE 缓冲。跨进程重连只读账本。
- review_token_hashes 仅用于核查单示例。留空不挂载工具。如启用，为每个获准主体登记其独立随机 Bearer 的 SHA-256 小写十六进制摘要，键为 HQIT sub。原值至少 32 个随机字符，交受控网关保管。网关注册 POST /mcp 的 get_review，入参为核查单 UUID 字段 id。服务端复核组资格、已有用户、记录所有权。工具不接受浏览器会话或正文身份。私网限制入口。
- 启用平台工具连接时设置 connections_enabled。受信同站反代 /workforce、/dios，构建时传 VITE_WORKBENCH_PLATFORM_TABS=1，按需启用 VITE_WORKBENCH_NATIVE_NON1=1。平台按登录主体检查权限。页面无需适配动画。切换和加载时仅向已登记的 iframe 原始源发送 `{type:"workbench.visibility",visible:boolean}`。接收端必须同时验证 `event.source === window.parent` 与 `event.origin` 等于已配置宿主源，独立窗口忽略消息。此通知不代表授权，宿主不处理页面回传。其他网页用 VITE_WORKBENCH_PAGES 的 view、title、origin、pathTemplate、openMode 登记。默认 CSP 仅允许同源嵌入，跨站请选择 browser。
- 页面由 frontend/src/Desk.jsx 注册，示例领域代码在 workbench/example.py。使用 ActionForm 时传入字段、手工提交回调和独立按钮。普通网页手动刷新即可核对结果。业务方若要演示真实控件，须自行处理页面同步、校验、接管及服务端提交。保存成功后可以引用，真实记录由后端按当前主体重取。浏览器向 /api/workbench/runtime 提交本轮，历史与后端签名不交给页面组装。

## 复用和验收

在项目根目录执行以下步骤。导出会覆盖目标中同名公共文件，保留业务适配器。目标应为受控的新目录或干净工作树。Web 宿主使用 frontend/package.json 中的依赖和 React 19，Python 宿主使用 requirements.txt。若已有 FastAPI 生命周期，可分别接入 agent_workbench.routes.install 和 agent_workbench.mcp.mount_mcp。也可以像示例一样只启用对话。关闭时移除配置并重启，保留 PostgreSQL 表和手工入口。

```sh
python scripts/export.py --ui "$HOST_UI" --python "$HOST_PY"
python scripts/export.py --ui "$HOST_UI" --python "$HOST_PY" --check
(cd frontend && npm ci && npm run build)
python -m pytest -q
(cd frontend && node controls.browser.mjs)
```

完整浏览器测试要求 Chrome，PLAYWRIGHT_MODULE 指向已有的 Playwright index.mjs 绝对路径。TEST_DATABASE_URL 只指向隔离测试库。测试使用合成身份源和模型响应，真实浏览器走 FastAPI、签名、MCP HTTP 和 PostgreSQL，验证单轮引用、刷新、重启、越权拒绝和进程退出。替换为正式受信站点后还需验证前台授权、模型选择工具及撤权。

### 普通页面回归（AN12）

使用上述独立测试库、Chrome 和 PLAYWRIGHT_MODULE。运行以下检查，测试代理仅在测试进程中放行同源静态页嵌入。Node 在浏览器外调用 MCP。普通 HTML 页不包含脚本，切换标签保留输入，刷新后才看见写入。

```sh
(cd frontend && VITE_WORKBENCH_PLATFORM_TABS=1 npm run build && node controls.browser.mjs)
CHECK_PLAIN_TAB=1 python -m pytest -qs
```
