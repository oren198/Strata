-- Strata migration: how a contribution reached the record (ADR 0019 D5).
--
-- `POST /contribute` accepts a contribution naming any scope and checks it against no session
-- binding, so a person reading the record needs to see that it came that way. The column holds
-- 'http' (over the HTTP API) or 'http+token' (the request also carried the Console token), and is
-- NULL for everything else: every contribution written before this migration, and every one that
-- came through the MCP server or the CLI. Nothing reads it into a prompt.
--
-- ADD COLUMN only: nothing existing is rewritten.

ALTER TABLE contributions
    ADD COLUMN received_via TEXT
    CHECK (received_via IS NULL OR received_via IN ('http', 'http+token'));
