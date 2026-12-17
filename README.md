<p align="center"><img src="docs/assets/mark.svg" width="64" alt=""></p>
<h1 align="center">Agent Workbench</h1>
<p align="center">把业务页面、前台助手和数字员工放在同一个工作台。</p>
<p align="center"><a href="README.en.md">English</a> · <a href="docs/quickstart.md">开发指南</a> · <a href="examples/review/README.md">核查单示例</a> · <a href="docs/operations.md">平台接入</a></p>

![在右侧保存核查单，在左侧引用同一份业务记录生成核查清单](docs/assets/workbench.png)

**Agent Workbench 是一套可以直接修改的全栈应用模板。** 用户可以手工操作业务页面，也可以把选中的记录交给助手。接入平台后，助手可以委派工作，用户可以在待办里答复数字员工的求助、查看交付和验收。

## 在本机打开工作台

安装 Docker 和 Compose v2，然后执行

```sh
git clone https://github.com/wwkdash01/agent-workbench.git my-app
cd my-app
cp .env.example .env
docker compose up -d --build --wait
```

打开 [127.0.0.1:18781](http://127.0.0.1:18781)，依次点击 **保存核查单 → 引用到对话**，发送「帮我列出核查步骤」。刷新页面，检查对话和单据是否还在。

本地预览只启动应用和 PostgreSQL。表单、页面引用和会话存储真实运行，助手按固定规则回复。无需账号或模型密钥，不会启动 DiOS、No.N1 或 HQIT-IdP，也不会派发工作。仅供本机使用，请勿录入敏感数据。

端口被占用时修改 `.env` 中的 `WORKBENCH_PORT` 并重启。执行 `docker compose down` 停止预览，数据卷会保留。

## 从哪里开始改

| 你要做的事 | 起点 |
| --- | --- |
| 换成自己的页面和表单 | [页面注册与引用](frontend/src/Desk.jsx) · [真实 URL 路由](frontend/src/main.jsx) |
| 换成自己的数据和权限 | [核查单读写与 MCP 工具](backend/workbench/example.py) |
| 调整导航、分栏和会话 | [工作台组件](frontend/ui/Shell.tsx) · [对话组件](frontend/ui/Conversation.tsx) |
| 查看流式响应和历史恢复 | [应用 Runtime](backend/agent_workbench/embedded_runtime.py) · [PostgreSQL 存储](backend/agent_workbench/runtime_store.py) |

## 接入真实平台

1. **登录与业务页面**　按[配置说明](docs/configuration.md)接入 HQIT-IdP，使用独立应用库。未启用助手时仍可手工操作。
2. **前台助手**　由运维提供 DiOS 的前台配置。参考[核查单示例](examples/review/README.md)，把业务操作封装成 MCP 工具。
3. **数字员工**　由运维在 No.N1 配好员工和任务类型，再按[工具与待办指南](docs/tools.md)验证委派、求助和验收。

[本地开发与测试](CONTRIBUTING.md) · [故障排查](docs/troubleshooting.md) · [安全说明](SECURITY.md) · [更新记录](CHANGELOG.md)
