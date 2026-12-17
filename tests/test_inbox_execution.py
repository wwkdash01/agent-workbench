"""Local work API projections and redispatch without a database or identity provider."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from fastapi import HTTPException

from agent_workbench.inbox import Inbox, payload


class ExecutionTests(IsolatedAsyncioTestCase):
    async def detail(self, mode, failure=None):
        work = dict(
            id="work", version=7, raw_state="bound", round_number=2, read_only=False,
            execution_mode=mode, execution_error=failure, specification={"title": "review"},
        )
        row = SimpleNamespace(
            work_id="work", version=6, app="test", source_sub="a", subject="a",
            submissions={}, thread_id="thread", updated_at=datetime.now(timezone.utc),
        )
        inbox = SimpleNamespace(
            slots=asyncio.Semaphore(1), authorize=None, request=AsyncMock(return_value={"work_item": work})
        )
        return await Inbox._detail(inbox, {}, row, set())

    async def test_dispatch_only_uses_verified_mode(self):
        for mode in ("independent", "delegated"):
            item = await self.detail(mode)
            body = {"expected_version": 7}
            self.assertEqual(payload("dispatch", body, item), dict(body, execution_mode=mode))
            for field in ("execution_mode", "subject", "actor", "delegation_ref"):
                with self.assertRaises(HTTPException) as denied:
                    payload("dispatch", {**body, field: "independent"}, item)
                self.assertEqual(denied.exception.status_code, 422)

    async def test_projection(self):
        for invalid in (None, "unknown", {"token": "secret"}):
            item = await self.detail(invalid, invalid)
            self.assertIsNone(item["execution_mode"])
            self.assertIsNone(item["execution_error"])
            self.assertNotIn("dispatch", item["actions"])
        for suffix in ("UNSUPPORTED", "FAILED", "REQUIRED"):
            error = "DELEGATED_TOOL_" + suffix
            self.assertEqual((await self.detail("delegated", error))["execution_error"], error)
