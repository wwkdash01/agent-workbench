<p align="center"><img src="docs/assets/mark.svg" width="64" alt=""></p>
<h1 align="center">Agent Workbench</h1>
<p align="center">Business pages, an AI assistant and delegated work in one application.</p>
<p align="center"><a href="README.md">简体中文</a> · <a href="docs/quickstart.md">Developer guide (ZH)</a> · <a href="examples/review/README.md">Example (ZH)</a></p>

![Review a delivery in a business tab and reference it in chat](docs/assets/workbench.png)

Start with a complete React, FastAPI and PostgreSQL application. Users can edit a record, reference it in chat and revisit the conversation. Connected deployments can delegate work and respond to requests from digital employees.

## Run locally

With Docker and Compose v2 installed, run

```sh
git clone https://github.com/wwkdash01/agent-workbench.git my-app
cd my-app
cp .env.example .env
docker compose up -d --build --wait
```

Open [the workbench](http://127.0.0.1:18781). Click **保存核查单** (save), then **引用到对话** (reference in chat). Send a message and refresh to check the saved record and conversation. The example UI is in Chinese.

The preview runs the app and PostgreSQL locally. It uses a shared demo identity and rule-based replies. It requires no model keys, contacts no platform and dispatches no work. Keep it on loopback and use sample data only. Change `WORKBENCH_PORT` in `.env` if needed. Run `docker compose down` to stop it and retain the volume.

## Make it yours

- Register your business view in [Desk.jsx](frontend/src/Desk.jsx) and its URL in [main.jsx](frontend/src/main.jsx).
- Replace the [review endpoints](backend/workbench/example.py) with your domain logic. Share ownership checks between manual actions and MCP tools.
- Keep [UI components](frontend/ui/) and [the application runtime](backend/agent_workbench/) in your source tree.
- Use the [production configuration](docs/configuration.md) for HQIT-IdP sign-in, DiOS chat and optional No.N1 delegation. Use a separate database.

[Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md)
