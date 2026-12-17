# 从示例到自己的应用

在仓库根目录复制 `.env.example` 为 `.env`，执行 `docker compose up -d --build --wait`。打开 [本地核查单](http://127.0.0.1:18781/example)。本地页面左下角会显示「本地演示 · 未连接平台」。整个预览共用一个演示身份。

## 改一项业务

1. 在 [Desk.jsx](../frontend/src/Desk.jsx) 修改核查对象的初始值。执行 `docker compose up -d --build --wait` 后刷新，检查新值。
2. 按[核查单示例](../examples/review/README.md)替换表单、保存接口和工具。保留手工入口，先验证未启用助手时可以独立完成业务。
3. 如要更换 URL，同时更新前端 [main.jsx](../frontend/src/main.jsx) 的入口判断、Desk 的路由白名单、后端 [main.py](../backend/workbench/main.py) 的直达路由。若保留演示，也同步修改 [demo.py](../backend/workbench/demo.py)。直接粘贴 URL 和刷新都应能进入同一页面。

## 换成真实服务

按[运维清单](operations.md)取得可用的配置和测试范围。另建应用库，启动[正式入口](configuration.md)，不要把平台凭据交给预览容器。平台侧服务独立部署。

| 操作 | 如何确认 |
| --- | --- |
| 登录 `/workspace` | 再次登录同一账号，本地用户 ID 不变 |
| 在 `/workbench/chat` 发一条消息 | DiOS 有对应轮次，刷新可见原回答 |
| 保存并引用核查单，请助手读取标题 | 有一次真实的 `get_review` 调用，标题与原单一致 |
| 明确要求已配置的员工立即核查 | `non1_delegate_work` 返回一份工作和轮次，核对实际派发记录 |
| 用缺项样例触发求助 | 从待办答复，分别核对答复签收、执行恢复、成果与验收 |

未启用的能力可以跳过。联调遇到异常先查[诊断步骤](troubleshooting.md)，写入结果不明时先查原记录。
