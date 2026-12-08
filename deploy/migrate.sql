CREATE TABLE IF NOT EXISTS evaluations (
 id BIGSERIAL PRIMARY KEY,
 trend_id TEXT NOT NULL,
 topic TEXT NOT NULL,
 predicted TEXT NOT NULL,
 label TEXT NOT NULL CHECK(label IN ('rising','falling','flat','uncertain')),
 evidence JSONB NOT NULL,
 note TEXT NOT NULL DEFAULT '',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS health_samples (
 at TIMESTAMPTZ PRIMARY KEY DEFAULT now(),
 details JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS editorial_drafts (
 id BIGSERIAL PRIMARY KEY, publication_key TEXT UNIQUE NOT NULL,
 trend_id TEXT NOT NULL, topic TEXT NOT NULL, body JSONB NOT NULL,
 evidence JSONB NOT NULL, model TEXT NOT NULL, generation_ms INT NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS article_reviews (
 id BIGSERIAL PRIMARY KEY, post_id BIGINT NOT NULL REFERENCES posts(id),
 reviewer_kind TEXT NOT NULL CHECK(reviewer_kind IN ('local_ai','agent_review','human')),
 reviewer TEXT NOT NULL, scores JSONB NOT NULL, note TEXT NOT NULL,
 body_snapshot JSONB NOT NULL, evidence_snapshot JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS video_media (
 entity_id TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,
 source_url TEXT NOT NULL, video_url TEXT NOT NULL, author TEXT NOT NULL,
 data BYTEA, mime TEXT, sha256 TEXT,
 fetched_at TIMESTAMPTZ, last_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),last_error TEXT,
 CHECK(data IS NULL OR octet_length(data)<=2000000)
);
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS priority INT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS jobs_priority_ready ON jobs(priority DESC,available_at,id) WHERE status IN ('pending','running');
CREATE TABLE IF NOT EXISTS trend_alerts (
 id BIGSERIAL PRIMARY KEY, trend_id TEXT NOT NULL, topic TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('new_topic','rising')),evidence JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),sent_at TIMESTAMPTZ,receipt TEXT
);
CREATE INDEX IF NOT EXISTS trend_alert_recent ON trend_alerts(trend_id,created_at DESC);
CREATE TABLE IF NOT EXISTS node_web_counts (
 node_id TEXT PRIMARY KEY,requests BIGINT NOT NULL DEFAULT 0,
 started_at TIMESTAMPTZ NOT NULL DEFAULT now(),updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
