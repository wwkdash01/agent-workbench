# Agent Workbench · S1.2 新应用模板

这是可以从空数据库启动的 React、FastAPI 和 PostgreSQL 项目。人类用户通过 HQIT 登录。模板包含当前用户接口和一个默认拒绝的业务操作示例。后续的对话、前台调用和 MCP 由 S1.3 接入。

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
