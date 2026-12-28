-- 1.27 (#319): what the Console shows about a review pass, recorded when the pass runs.
--
-- review_passes gains:
--   at_decision        for a pass the counter started, the decision count it started at
--                      (milestone * every, as `every` was then).
--   no_judge           1 when the pass ran without the judge, 0 when it had one.
--   skip_reasons_json  {scope id: reason} for each scope the pass got to: cap_reached,
--                      judge_failed or none.
--   stopped_early      1 when the pass did not run to its end, 0 when it did.
-- judge_usage gains pass_id, written only for the calls a review pass makes.
--
-- Additive: every column is nullable, no row is changed. NULL on an older row means "not recorded".

ALTER TABLE review_passes ADD COLUMN at_decision INTEGER;
ALTER TABLE review_passes ADD COLUMN no_judge INTEGER;
ALTER TABLE review_passes ADD COLUMN skip_reasons_json TEXT;
ALTER TABLE review_passes ADD COLUMN stopped_early INTEGER;

ALTER TABLE judge_usage ADD COLUMN pass_id TEXT;
CREATE INDEX idx_judge_usage_pass ON judge_usage(pass_id) WHERE pass_id IS NOT NULL;
