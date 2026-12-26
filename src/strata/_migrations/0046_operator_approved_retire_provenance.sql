-- Retirements that enacted an approved retirement request record retired_by 'operator-approved'.
-- A row changes only when it is the one row that the request's approval can have written: same
-- scope, directive, session, kind and notice, dated between the request and the approval. An
-- approval that only recorded an earlier retirement, or two rows that fit, change nothing.
UPDATE retirements
SET retired_by = 'operator-approved'
WHERE id IN (
    SELECT MIN(r.id)
    FROM retirement_requests AS q
    JOIN review_acts AS a
      ON a.item_id = q.id AND a.scope_id = q.scope_id
     AND a.action = 'approve' AND a.reason IS NULL
    JOIN retirements AS r
      ON r.scope_id = q.scope_id AND r.directive_id = q.directive_id
     AND r.retired_by = 'scope-session' AND r.cause = 'act'
     AND r.actor_session_id = q.actor_session_id
     AND r.kind = q.kind AND r.notice = q.notice
     AND r.created_at BETWEEN q.requested_at AND a.created_at
    WHERE q.disposition = 'approved'
    GROUP BY q.id
    HAVING COUNT(DISTINCT r.id) = 1
);
