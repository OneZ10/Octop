-- Expert push: per-user copies of a published expert plus its declarative deps.
ALTER TABLE agents ADD COLUMN pushed_by_user_id INTEGER DEFAULT NULL;

CREATE TABLE IF NOT EXISTS expert_push (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  push_id TEXT NOT NULL UNIQUE,
  published_expert_id TEXT NOT NULL REFERENCES published_experts(published_expert_id),
  target_user_id INTEGER NOT NULL REFERENCES users(id),
  agent_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  pushed_by INTEGER NOT NULL,
  pushed_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  source_updated_at INTEGER,
  error TEXT,
  UNIQUE(published_expert_id, target_user_id)
);
CREATE INDEX IF NOT EXISTS idx_expert_push_target ON expert_push(target_user_id, status, id);
CREATE INDEX IF NOT EXISTS idx_expert_push_published ON expert_push(published_expert_id, id);
CREATE INDEX IF NOT EXISTS idx_agents_pushed_by ON agents(pushed_by_user_id);

CREATE TABLE IF NOT EXISTS expert_push_source (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  push_source_id TEXT NOT NULL UNIQUE,
  published_expert_id TEXT NOT NULL REFERENCES published_experts(published_expert_id),
  kind TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  UNIQUE(published_expert_id, kind, source_ref)
);
CREATE INDEX IF NOT EXISTS idx_expert_push_source_published ON expert_push_source(published_expert_id, id);

UPDATE _schema_version SET version = 27;
