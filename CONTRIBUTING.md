# 开发与测试

使用 Python 3.12、Node.js 24、Chrome 和独立的 PostgreSQL 测试库。以下命令在仓库根目录执行。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt pytest
(cd frontend && npm ci --ignore-scripts && npm run typecheck && npm run build)
npm install --prefix .local/browser playwright@1.56.1
export PLAYWRIGHT_MODULE="$PWD/.local/browser/node_modules/playwright/index.mjs"
```

将 `TEST_DATABASE_URL` 指向允许建 schema 且库名以 `_test` 结尾的专用数据库。测试会创建和清理自己的 schema。不要使用业务库或预览库。

```sh
python -m pytest -q
(cd frontend && node controls.browser.mjs && node inbox.browser.mjs)
docker compose up -d --build --wait
node tests/preview.browser.mjs
docker compose down
```

自定义端口时给浏览器测试传入相同的 `WORKBENCH_PORT`。压力测试单独使用 `INBOX_LOAD=1`，需要足够的文件描述符和隔离资源。离线安装回归从 Git HEAD 打包，需先提交待测更改。

## 变更范围

业务页面放在 `frontend/src`，领域接口放在 `backend/workbench`。公共 UI 和 Runtime 分别位于 `frontend/ui` 与 `backend/agent_workbench`。修改公共模块时覆盖启用与关闭助手两种情况。提交变更请说明用户操作、验证步骤和兼容性影响。截图只使用合成数据。

## 版本

源码模板按 Git 提交定位。发布时采用语义化版本，破坏现有接入契约时升级主版本并记录迁移方法。未发布的改动写入 [CHANGELOG](CHANGELOG.md)。
