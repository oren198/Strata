-- 1.27 (#319): what the Console shows about a review pass, recorded when the pass runs.
--
-- review_passes gains:
--   at_decision        for a pass the counter started, the decision count it started at
--                      (milestone * every, as `every` was then).
--   no_judge           1 when the pass ran without the judge, 0 when it had one.
--   skip_reasons_json  {scope id: reason} for each scope the pass got to: cap_reached,
--                      judge_failed or none.
--   stopped_early      1 when the pass did not run to its end, 0 when it did.
-- review_pass_usage  which judge_usage rows are a pass's own calls. A table of its own, so this
--                    file does not depend on judge_usage's shape.
--
-- Additive: the new columns are nullable, no row is changed. NULL on an older row means
-- "not recorded".

ALTER TABLE review_passes ADD COLUMN at_decision INTEGER;
ALTER TABLE review_passes ADD COLUMN no_judge INTEGER;
ALTER TABLE review_passes ADD COLUMN skip_reasons_json TEXT;
ALTER TABLE review_passes ADD COLUMN stopped_early INTEGER;

CREATE TABLE review_pass_usage (
    usage_id TEXT PRIMARY KEY,
    pass_id  TEXT NOT NULL
);
CREATE INDEX idx_review_pass_usage_pass ON review_pass_usage(pass_id);
