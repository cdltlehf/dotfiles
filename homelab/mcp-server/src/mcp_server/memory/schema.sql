PRAGMA journal_mode = DELETE;

CREATE TABLE IF NOT EXISTS chunks (
    content_hash TEXT NOT NULL,
    headings_json TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT NOT NULL,
    embedding BLOB NOT NULL,
    PRIMARY KEY (headings_json, content_hash, model)
);
