-- The assistant's database: D1 on Cloudflare, state/app.db locally. Safe to run again.
-- Apply to D1 with: npx wrangler d1 execute pc141-app --remote -c cloudflare/wrangler.jsonc --file storage/schema.sql

-- Questions (and reports) per visitor per UTC day. `who` is a hash of the IP address and the day,
-- not the address; rows are deleted the next day.
CREATE TABLE IF NOT EXISTS usage (
  who TEXT NOT NULL,
  day TEXT NOT NULL,
  kind TEXT NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (who, day, kind)
);

-- "This answer is wrong" reports: the only questions the assistant keeps.
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  created TEXT NOT NULL,
  question TEXT NOT NULL,
  answer TEXT NOT NULL,
  comment TEXT NOT NULL DEFAULT '',
  index_built TEXT
);
