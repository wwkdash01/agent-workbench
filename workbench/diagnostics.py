"""Explicit read-only checks. Do not start a run, grant access or issue a tool call."""

import asyncio
from dataclasses import replace

import psycopg
from fastapi import Depends, HTTPException, Request

from .identity import eligible


def register(app, cfg, runtime, checks, current_user):
    def operator(request: Request, user=Depends(current_user)):
        if not checks.get("group"):
            raise HTTPException(404)
        eligible(request.app.state.hqit, replace(cfg, group=checks["group"]), user["sub"])
        return user

    @app.get("/api/check")
    async def report(user=Depends(operator)):
        rows = []

        def add(label, status, owner, hint):
            rows.append(dict(label=label, status=status, owner=owner, hint=hint))

        add("应用身份", "通过", "身份管理员", "本次登录、应用资格及自检组均有效。")
        try:
            async with await psycopg.AsyncConnection.connect(cfg.dsn, connect_timeout=3) as conn:
                await conn.execute("SELECT 1 FROM example_review WHERE owner=%s LIMIT 1", (user["id"],))
            add("应用数据库", "通过", "应用部署", "可读取本人核查单表。")
        except psycopg.Error:
            add("应用数据库", "不可用", "应用部署", "检查连接、迁移与表权限。")
        if not runtime:
            add("助手", "未启用", "应用部署", "手工核查可继续使用。")
            return dict(rows=rows)
        service = app.state.workbench_runtime
        if runtime.get("connections_enabled") is True:

            async def status(audience):
                try:
                    async with asyncio.timeout(6):
                        code, data = await service.dios.connection(user["sub"], audience, "status")
                    if code == 200:
                        return "已连接" if data.get("connected") is True else "未连接"
                    return {401: "未授权", 403: "未授权", 404: "无法核实"}.get(code, "不可用")
                except Exception:
                    return "不可用"

            for name, result in zip(("No.N1", "DiOS"), await asyncio.gather(status("non1"), status("dios"))):
                add(
                    name + " 个人连接",
                    result,
                    "平台运维",
                    "检查应用信任、前台绑定与本人连接。连接不证明可调用工具。",
                )
        else:
            add("个人连接", "未启用", "平台运维", "未配置查询接口。")
        add("前台对话", "无法核实", "平台运维", "需在对话页另行发送一轮，核对前台权限、模型与流式响应。")
        mounted = bool(runtime.get("review_token_hashes"))
        add(
            "get_review 示例工具",
            "已挂载" if mounted else "未启用",
            "业务开发",
            "仅检查本机挂载。请另行核对工具授权、员工身份与单据归属。",
        )
        add(
            "委派工具权限",
            "无法核实",
            "平台运维",
            "核对 non1_delegate_work、部门写权限及员工可见范围。自检不会创建工作。",
        )
        if runtime.get("inbox"):
            try:
                async with asyncio.timeout(5):
                    inbox = app.state.workbench_inbox
                    response = await inbox.client.get(
                        "work-changes",
                        params=dict(wait_seconds=0, limit=1),
                        headers={"Authorization": "Bearer " + inbox.token},
                    )
                    if response.status_code in (401, 403):
                        result = "未授权"
                    elif response.is_success and isinstance(response.json().get("items"), list):
                        result = "通过"
                    else:
                        result = "不可用"
            except Exception:
                result = "不可用"
            add("待办订阅读取", result, "平台运维", "仅核实本应用读取接口。未签收事件或代替本人处理。")
        else:
            add("待办订阅读取", "未启用", "应用部署", "检查订阅地址和独立令牌挂载。")
        return dict(rows=rows, employee=checks.get("employee"), sample=checks.get("sample"))
