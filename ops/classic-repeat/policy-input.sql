-- A writer may publish only the original external strategy authority's dated decision.
-- An empty row leaves the evaluator in its existing policy-unavailable state.
CREATE TABLE IF NOT EXISTS bob_classic_policy_input_v1(
  id INTEGER PRIMARY KEY CHECK(id=1),
  payload TEXT NOT NULL CHECK(json_valid(payload))
);
