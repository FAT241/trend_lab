CREATE TABLE IF NOT EXISTS jobs (
 id BIGSERIAL PRIMARY KEY,
 kind TEXT NOT NULL,
 dedup_key TEXT NOT NULL UNIQUE,
 payload JSONB NOT NULL DEFAULT '{}',
 priority INT NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','running','done','dead')),
 attempts INT NOT NULL DEFAULT 0,
 max_attempts INT NOT NULL DEFAULT 6,
 available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 lease_until TIMESTAMPTZ,
 worker_id TEXT,
 lease_token TEXT,
 last_error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 completed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(kind,available_at) WHERE status IN ('pending','running');
CREATE TABLE IF NOT EXISTS workers (
 id TEXT PRIMARY KEY, role TEXT NOT NULL,
 heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 current_job BIGINT, meta JSONB NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS events (
 id BIGSERIAL PRIMARY KEY,
 at TIMESTAMPTZ NOT NULL DEFAULT now(),
 level TEXT NOT NULL, worker_id TEXT NOT NULL,
 event TEXT NOT NULL, job_id BIGINT,
 details JSONB NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS events_at ON events(at DESC);
CREATE TABLE IF NOT EXISTS entities (
 id TEXT PRIMARY KEY,
 kind TEXT NOT NULL,
 title TEXT NOT NULL, url TEXT NOT NULL,
 author TEXT,
 created_at TIMESTAMPTZ,
 first_seen TIMESTAMPTZ NOT NULL DEFAULT now(),
 last_seen TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS observations (
 id BIGSERIAL PRIMARY KEY,
 entity_id TEXT NOT NULL REFERENCES entities(id),
 job_id BIGINT NOT NULL REFERENCES jobs(id),
 observed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 provider TEXT NOT NULL DEFAULT 'creative_center',
 country TEXT NOT NULL, period INT NOT NULL,
 rank INT NOT NULL,
 views BIGINT NOT NULL,
 lifetime_views BIGINT,
 posts BIGINT,
 engagement DOUBLE PRECISION,
 likes BIGINT,
 comments BIGINT,
 shares BIGINT,
 curve JSONB NOT NULL DEFAULT '[]',
 source_updated_at TIMESTAMPTZ,
 worker_id TEXT NOT NULL,
 UNIQUE(entity_id,job_id)
);
CREATE INDEX IF NOT EXISTS obs_entity_time ON observations(entity_id,period,observed_at DESC);
CREATE INDEX IF NOT EXISTS obs_time ON observations(observed_at DESC);
CREATE TABLE IF NOT EXISTS trends (
 id TEXT PRIMARY KEY, topic TEXT NOT NULL,
 score DOUBLE PRECISION NOT NULL,
 basis TEXT NOT NULL,
 evidence JSONB NOT NULL,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS posts (
 id BIGSERIAL PRIMARY KEY, slug TEXT UNIQUE NOT NULL,
 trend_id TEXT NOT NULL,
 title TEXT NOT NULL, summary TEXT NOT NULL,
 body JSONB NOT NULL, evidence JSONB NOT NULL,
 model TEXT NOT NULL, generation_ms INT NOT NULL,
 published_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 publication_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS post_aliases (
 post_id BIGINT PRIMARY KEY REFERENCES posts(id),
 canonical_id BIGINT NOT NULL REFERENCES posts(id),
 CHECK(post_id<>canonical_id)
);
CREATE OR REPLACE VIEW published_posts AS
 SELECT p.* FROM posts p WHERE NOT EXISTS (SELECT 1 FROM post_aliases a WHERE a.post_id=p.id);
CREATE TABLE IF NOT EXISTS notifications (
 id BIGSERIAL PRIMARY KEY,
 post_id BIGINT REFERENCES posts(id),
 channel TEXT NOT NULL,
 sent_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 receipt TEXT,
 UNIQUE(post_id,channel)
);
CREATE TABLE IF NOT EXISTS runtime (
 key TEXT PRIMARY KEY, value JSONB NOT NULL,
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS watchlist (
 id BIGSERIAL PRIMARY KEY, url TEXT UNIQUE NOT NULL,
 label TEXT NOT NULL DEFAULT '', active BOOLEAN NOT NULL DEFAULT true,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
