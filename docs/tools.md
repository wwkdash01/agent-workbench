# MCP 和 Skill 开发

## 一项读取用例

核查单工具以 get_review 为名。参数只含 id，值为已保存核查单的 UUID。成功返回 id、title、focus 三个字段，focus 是 quality 或 quantity。示例 HTTP 入口为同站 /mcp，协议为 Streamable HTTP。应用方在 backend/workbench/example.py 的 register 注册工具，把同一个 read(uid,id) 给手工接口与工具使用。离开授权范围时统一拒绝，不返回记录存在性。

1. 跟网关登记工具名、输入与回执。示例工具启用时由平台为每个合成主体生成独立的高熵随机令牌，至少 32 字符。runtime.review_token_hashes 的键为 HQIT sub，值是对应令牌的 SHA-256 小写十六进制。原值只由受信网关保管。示例静态映射只适合隔离试用，正式环境应替换为部署方提供的受限主体认证。用户与员工、管理和订阅身份不能混用。
2. 人工保存单据后由 resolve 根据当前用户重新读取。引用上下文只保留已核验的 ID。真实前台调用工具时再次验证主体、应用资格和记录所有权。派工来源在服务端与当轮签名绑定，决不能相信工具入参中的 operator 或 owner。
3. 使用 agent_workbench.mcp.mount_mcp(app,server,authorize) 挂载业务服务。业务方只维护三个部分，分别为授权回调、工具声明和调用处理。写用例以一次完整业务动作为界，由领域服务统一执行，校验版本、幂等键、操作者和业务对象。遇到未知结果只能查原回执。

## 派工工具更新

升级 No.N1 后，在 DiOS 重新发现 `non1_delegate_work` 和 `non1_dispatch_work`，核对注册的输入 Schema 含可选 `execution_mode` 并更新注册摘要。首次派工默认 `independent`，仅在用户明确要求代表本人执行时选择 `delegated`。前台摘要从回执读取工作编号、轮次和实际执行方式。返工派发由服务端重读原工作并沿用原方式，缺失或未知时停止派发。浏览器不传执行方式或身份。代理失败不得改用员工权限重试。

## 员工约定

平台侧把 Skill 与已发布员工、可见输入及工具权限绑定。可以从下列任务说明开始。员工应读取核查单并核对指定字段。缺少必要信息时用正式求助机制请求本人补充，已收到答案后沿原工作继续。完成时交付结构化结果和可核验工件。禁止自行批准、验收或采用。该段文字本身不会发布员工或授予工具权限。

前台只针对明确“立即执行”的意图调用一次 non1_delegate_work。用户只要求草稿时不要派工。本人在工作台的回复、退回、返修和显式派发分步提交。系统审批保留独立边界。收到回执不代表原运行已继续。

## 宿主接线

已有 FastAPI 项目用 agent_workbench.routes.install，传入 app、current_user、origin、config、engine、resolve。current_user 返回含 sub 的已验证登录信息。resolve(user,raw) 校验对象并返回上下文列表。inbox_authorize(user,work_item,reference_snapshot) 是异步业务归属复核，返回布尔值。登录依赖有额外参数时提供 inbox_recheck(request) 返回当前用户。宿主数据库必须为 PostgreSQL。SSE 只通知授权快照变化。详情、附件和提交均重新授权。artifact(user,item,artifact_id) 校验运行与工件大小、摘要，采用前仍需检查业务版本和结构。

## 附录 · 可选页面协作

普通 URL 页面刷新即可核实写入。可在构建时通过 VITE_WORKBENCH_PAGES 配置 view、title、origin、pathTemplate、openMode。跨站默认用浏览器打开。需要展示表单时复用真实控件和后端校验，一次用例最多一段。可见性消息只用于页面展示，接收时核对父窗口与源，不能用来授权或自动提交。

### 接收人覆盖和撤权

接入方可向 install 传异步 inbox_recipient(source_sub,work_id,reference_snapshot)。它从受信业务库查当前归属和资格，返回一位用户的 sub，找不到则返回 None。未指定回调时默认原派工人。替代收件必须同时提供 inbox_authorize(user,work_item,reference_snapshot) 复核当前用户的业务权限。示例应用在 workbench/main.py 中复查 HQIT 应用资格。替代人本人签名仅额外携带 source_sub，不能转用原人的身份、线程、原文、口令或令牌。

业务归属或对象权限变更提交后，在宿主后端执行 await app.state.workbench_inbox.recheck(work_id) 复核并唤醒新旧接收端。成员停用或失去整体应用资格后，用 await app.state.workbench_inbox.revoke(subject) 撤回该主体的全部收件，恢复资格后对相关工作单独重核。两者均为受信后端调用，不得接受来自页面或模型的任意主体。没有授权变化通知的系统只能在下次读取、窗口切回或本人操作时发现上游撤权。
