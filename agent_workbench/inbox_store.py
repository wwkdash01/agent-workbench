"""Durable delivery ledger. No titles, prompts or operator credentials in events."""

from .runtime_store import transaction


class InboxStore:
    def __init__(self, engine, app):
        self.engine = engine
        self.app = app

    @transaction
    def initialize(self, q):
        q("SELECT pg_advisory_xact_lock(330502)")
        q("""
        CREATE TABLE IF NOT EXISTS wb_inbox_leases (
            app text PRIMARY KEY, owner text NOT NULL, deadline timestamptz NOT NULL
        );
        CREATE TABLE IF NOT EXISTS wb_inbox_events (
            app text, event_id text, digest text NOT NULL,
            PRIMARY KEY(app,event_id)
        );
        CREATE TABLE IF NOT EXISTS wb_inbox (
            app text, subject text, work_id text, intent text NOT NULL,
            version bigint NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY(app,subject,work_id)
        );
        CREATE TABLE IF NOT EXISTS wb_inbox_reads (
            app text, subject text, item text, PRIMARY KEY(app,subject,item)
        );
        CREATE TABLE IF NOT EXISTS wb_inbox_submissions (
            app text, subject text, work_id text, version bigint, item text, action text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(app,subject,work_id,version,item)
        );
        CREATE TABLE IF NOT EXISTS wb_inbox_changes (
            app text, subject text, revision bigint NOT NULL, PRIMARY KEY(app,subject)
        );
        CREATE INDEX IF NOT EXISTS wb_turns_intent ON wb_turns(run_id)
        """)

    @transaction
    def lease(self, q, owner, release=False):
        if release:
            q("DELETE FROM wb_inbox_leases WHERE app=:app AND owner=:owner", app=self.app, owner=owner)
            return
        return bool(
            q(
                """
            INSERT INTO wb_inbox_leases VALUES (:app,:owner,now()+interval '45 seconds')
            ON CONFLICT(app) DO UPDATE SET owner=:owner,deadline=excluded.deadline
            WHERE wb_inbox_leases.owner=:owner OR wb_inbox_leases.deadline<now()
            RETURNING owner
        """,
                app=self.app,
                owner=owner,
            ).first()
        )

    def _signal(self, q, subject):
        q(
            """INSERT INTO wb_inbox_changes VALUES (:app,:s,1)
             ON CONFLICT(app,subject) DO UPDATE SET revision=wb_inbox_changes.revision+1""",
            app=self.app,
            s=subject,
        )

    @transaction
    def revisions(self, q, subjects):
        return dict(
            q(
                """SELECT subject,revision FROM wb_inbox_changes
                         WHERE app=:app AND subject=ANY(:ids)""",
                app=self.app,
                ids=subjects,
            ).all()
        )

    @transaction
    def ingest(self, q, event):
        args = dict(app=self.app, eid=event["event_id"], digest=event["digest"])
        inserted = q(
            """INSERT INTO wb_inbox_events VALUES (:app,:eid,:digest)
                        ON CONFLICT DO NOTHING RETURNING digest""",
            **args,
        ).first()
        if not inserted:
            return (
                q(
                    """SELECT digest FROM wb_inbox_events
                        WHERE app=:app AND event_id=:eid""",
                    **args,
                ).scalar_one()
                == args["digest"]
            )
        args.update(s=event["subject"], w=event["work_id"], i=event["intent_id"], v=event["version"])
        # Keep unbound deliveries too. Resolve only against the same owner's
        # committed runtime ledger at read time, even after a lost tool response.
        changed = q(
            """
            INSERT INTO wb_inbox(app,subject,work_id,intent,version) VALUES (:app,:s,:w,:i,:v)
            ON CONFLICT(app,subject,work_id) DO UPDATE SET
                version=excluded.version, updated_at=now()
            WHERE wb_inbox.intent=excluded.intent AND wb_inbox.version<=excluded.version
            RETURNING version
        """,
            **args,
        ).first()
        if changed:
            self._signal(q, args["s"])
        return True

    @transaction
    def snapshot(self, q, subject):
        rows = q(
            """
            SELECT n.*, source.thread_id, source.reference_snapshot,
                   (SELECT jsonb_object_agg(item, version) FROM wb_inbox_submissions s
                    WHERE s.app=n.app AND s.subject=n.subject AND s.work_id=n.work_id
                    AND s.version>=n.version) submissions
            FROM wb_inbox n
            JOIN LATERAL (
                SELECT min(t.id) thread_id, (jsonb_agg(r.reference_snapshot)->0) reference_snapshot FROM wb_turns r JOIN wb_threads t ON r.thread_id=t.id
                WHERE r.run_id=n.intent AND t.owner_id=n.subject HAVING count(*)=1
            ) source ON true
            WHERE n.app=:app AND n.subject=:s ORDER BY updated_at DESC,work_id
        """,
            app=self.app,
            s=subject,
        ).all()
        read = set(
            q(
                "SELECT item FROM wb_inbox_reads WHERE app=:app AND subject=:s", app=self.app, s=subject
            ).scalars()
        )
        return rows, read

    @transaction
    def read(self, q, subject, item):
        if q(
            """INSERT INTO wb_inbox_reads VALUES (:app,:s,:id)
                ON CONFLICT DO NOTHING RETURNING item""",
            app=self.app,
            s=subject,
            id=item,
        ).first():
            self._signal(q, subject)

    @transaction
    def reserve(self, q, row, item, version, action, release=False):
        args = dict(a=self.app, s=row.subject, w=row.work_id, i=item, v=version, op=action)
        if release:
            q(
                """DELETE FROM wb_inbox_submissions WHERE app=:a AND subject=:s
                 AND work_id=:w AND version=:v AND item=:i AND action=:op""",
                **args,
            )
        elif not q(
            """INSERT INTO wb_inbox_submissions(app,subject,work_id,version,item,action)
                      VALUES (:a,:s,:w,:v,:i,:op) ON CONFLICT DO NOTHING RETURNING item""",
            **args,
        ).first():
            return False
        self._signal(q, row.subject)
        return True
