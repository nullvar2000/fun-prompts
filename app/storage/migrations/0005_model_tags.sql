-- 0005_model_tags.sql — tags on models, not just endpoints.
--
-- One endpoint can serve several models of very different strengths, and the
-- gallery's "find the apps made by that strong model" question is about the
-- model, not the box it ran on. A model's tags inherit onto its builds the way
-- an endpoint's already do, with ``model`` recorded as their source. SQLite
-- cannot extend a CHECK constraint in place, so ``build_tags`` is rebuilt:
-- same columns, same index, one extra allowed value.

CREATE TABLE model_tags (
    model_row_id  INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE,
    tag           TEXT NOT NULL,
    PRIMARY KEY (model_row_id, tag)
);

ALTER TABLE build_tags RENAME TO build_tags_old;

CREATE TABLE build_tags (
    build_id  INTEGER NOT NULL REFERENCES builds(id) ON DELETE CASCADE,
    tag_id    INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source    TEXT NOT NULL CHECK (source IN ('endpoint', 'model', 'derived', 'manual')),
    PRIMARY KEY (build_id, tag_id)
);
INSERT INTO build_tags SELECT * FROM build_tags_old;
DROP TABLE build_tags_old;
CREATE INDEX build_tags_tag_idx ON build_tags(tag_id);
