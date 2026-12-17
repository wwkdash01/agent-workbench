# 开发者快速开始

向交付人索取安装包、独立渠道提供的 SHA-256、已配置的开发环境地址和两个测试账号。平台运维提供专用前台、员工、可见的测试输入、测试部门及可用工具清单。部署方注入配置与独立空库。缺项先看[交接清单](operations.md)，不要索取管理员口令。

## 从空目录启动

先核对摘要。使用 Python 3.12、Node 24 或 26。在允许访问依赖源的开发环境执行下列命令。安装步骤本身离线，不覆盖已有文件，无需 Git 和平台 CLI。

```sh
shasum -a 256 agent-workbench.pyz
python3.12 agent-workbench.pyz my-app
cd my-app
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
(cd frontend && npm ci --ignore-scripts && VITE_WORKBENCH_PLATFORM_TABS=1 npm run build)
.venv/bin/python -m uvicorn workbench.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

启动前由部署系统设置 WORKBENCH_CONFIG，指向后端可读的绝对路径。使用交付域名访问站点，回环端口供反代。RELEASE 记录版本。现有应用只复用公共组件时，在安装目录运行下列导出命令。选择新目录，导出会覆盖同名文件；只运行第二行可以核验已导出的文件。

```sh
python scripts/export.py --python "$HOST_PY" --ui "$HOST_UI"
python scripts/export.py --python "$HOST_PY" --ui "$HOST_UI" --check
```

## 一页业务的最小验证

1. 记录 T0 收包时间。打开 /workspace，用已分配的 HQIT 账号首次登录，记录 T1。可用自检组账号运行[只读自检](troubleshooting.md)。
2. 打开 /workbench/chat，亲自发送“请用一句话说明可以怎样协助我”，记录真实流式首答 T2。首次需要授权时按界面连接，回到对话后自行确认下一步。
3. 打开 /example，保存合成核查单。选择“引用到对话”，发送“请用 get_review 读取引用的核查单，只给出它的标题”。记录首个工具回执 T3。刷新同一标签，点击“读取记录”，确认读取的是本人已保存单据，记录 T4。示例仅在当前标签保存本人最近一笔标识。
4. 按运维给出的测试范围发出明确委派，例如“让已登记的核查员工按指定输入核查当前单据，立即执行，交给我验收”。补齐必要的部门、员工和输入，核实一次 non1_delegate_work、一份工作、一轮派发，记录 T5。不要以演示文字推断执行成功。
5. 切回业务页，等待测试员工真实求助。打开我的待办，核对工作、轮次与问题后回复，分别核实签收、恢复与交付，记录 T6。没有收到问题时查原工作，先确认测试夹具确有缺项。不要重复派发。

## 换成自有业务

开发者填三项业务信息，分别为页面路由与标签、业务对象标识及归属规则、工具契约。改动限于自己的业务文件。第一步在 frontend/src/Desk.jsx 的 entries、allowed 和 renderPage 接一页，主入口 main.jsx 和 workbench/main.py 同步登记需要直达的路由。第二步替换 workbench/example.py 中的手动读写、引用解析和归属复核。第三步接入[一项业务工具](tools.md)，使用默认待办、文字回复和验收。无需编写事件消费或 SSE。所需业务开发、等待与求助都计入耗时。T2 目标半个工作日，真实时长以日志为准。

### 收件人与恢复

默认由经核实的原派工人收件。业务可在宿主后端决定另一位符合资格的接收人。归属未核实时不向个人显示。管理员可按[运维说明](operations.md)在应用库受限核对。替代接收人看不到原始会话，只有本人获得业务权限和平台操作资格时才能提交。切回页面和打开待办会重新核验。
