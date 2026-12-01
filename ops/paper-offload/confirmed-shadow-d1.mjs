// Storage adapter for confirmed_scenario_shadow. Bind a private D1 database.
export const schema = `CREATE TABLE IF NOT EXISTS bob_confirmed_shadow_state_v1 (
  stream TEXT PRIMARY KEY,
  owner_epoch INTEGER NOT NULL CHECK(owner_epoch > 0),
  revision INTEGER NOT NULL CHECK(revision > 0),
  checked_at INTEGER NOT NULL,
  payload TEXT NOT NULL CHECK(json_valid(payload) AND json_type(payload) = 'object'
    AND json_type(payload, '$.checkedAt') IS NULL)
) STRICT`;

export const statements = {
  initialize: `INSERT INTO bob_confirmed_shadow_state_v1
    (stream, owner_epoch, revision, checked_at, payload) VALUES (?, 1, 1, ?, ?)
    ON CONFLICT(stream) DO NOTHING`,
  heartbeat: `UPDATE bob_confirmed_shadow_state_v1
    SET checked_at = ?1, revision = revision + 1
    WHERE stream = ?2 AND owner_epoch = ?3 AND revision = ?4 AND checked_at < ?1`,
  transition: `UPDATE bob_confirmed_shadow_state_v1
    SET checked_at = ?1, revision = revision + 1, payload = ?5
    WHERE stream = ?2 AND owner_epoch = ?3 AND revision = ?4 AND checked_at < ?1`,
  transfer: `UPDATE bob_confirmed_shadow_state_v1
    SET owner_epoch = owner_epoch + 1, revision = revision + 1
    WHERE stream = ? AND owner_epoch = ? AND revision = ?`,
  read: `SELECT owner_epoch, revision, checked_at, payload
    FROM bob_confirmed_shadow_state_v1 WHERE stream = ?`
};

function splitState(state) {
  const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const count = value => Number.isSafeInteger(value) && value >= 0;
  // Match the complete checkpoint contract of stage_shadow_checkpoint.py.
  // A valid version and clock alone are not sufficient to replace a ledger.
  if (!object(state) || state.version !== 'confirmed-scenario-shadow-v1'
      || state.realOrders !== false
      || !Number.isSafeInteger(state.checkedAt)
      || !Number.isSafeInteger(state.startedAt)
      || state.startedAt <= 0 || state.startedAt > state.checkedAt
      || !Array.isArray(state.active) || !Array.isArray(state.recent)
      || !object(state.profiles) || !object(state.lastBars)
      || !count(state.scenarios) || !count(state.capacityRejected))
    throw new Error('Invalid shadow checkpoint');
  const {checkedAt, ...body} = state;
  // JSON.stringify would silently turn NaN/Infinity into null and omit
  // undefined object fields. Never acknowledge such a changed checkpoint.
  const payload = JSON.stringify(body, (_key, value) => {
    if (typeof value === 'number' && (!Number.isFinite(value)
        || (Number.isInteger(value) && !Number.isSafeInteger(value))))
      throw new Error('Non-interoperable numeric shadow checkpoint value');
    if (value === undefined || typeof value === 'function' || typeof value === 'symbol')
      throw new Error('Non-JSON shadow checkpoint value');
    return value;
  });
  return [checkedAt, payload];
}

function validateFence(stream, checkpoint) {
  if (!checkpoint || typeof stream !== 'string' || stream.length === 0
      || checkpoint.stream !== stream
      || !Number.isSafeInteger(checkpoint.ownerEpoch) || checkpoint.ownerEpoch <= 0
      || !Number.isSafeInteger(checkpoint.revision) || checkpoint.revision <= 0)
    throw new Error('Invalid stream checkpoint fence');
}

export async function readCheckpoint(db, stream) {
  const row = await db.prepare(statements.read).bind(stream).first();
  if (!row) return null;
  const state = {...JSON.parse(row.payload), checkedAt: row.checked_at};
  splitState(state); // Reject incomplete persisted snapshots before reuse.
  const checkpoint = {stream, ownerEpoch: row.owner_epoch, revision: row.revision, state};
  validateFence(stream, checkpoint);
  return checkpoint;
}

export async function initializeCheckpoint(db, stream, state) {
  const [checkedAt, payload] = splitState(state);
  const result = await db.prepare(statements.initialize).bind(stream, checkedAt, payload).run();
  return result.meta.changes === 1;
}

export async function persistTick(db, stream, checkpoint, state) {
  const [checkedAt, body] = splitState(state);
  validateFence(stream, checkpoint);
  if (checkpoint.revision === Number.MAX_SAFE_INTEGER)
    throw new Error('Checkpoint revision exhausted');
  const [, previousBody] = splitState(checkpoint.state);
  if (state.startedAt !== checkpoint.state.startedAt
      || state.scenarios < checkpoint.state.scenarios
      || state.capacityRejected < checkpoint.state.capacityRejected)
    throw new Error('Invalid checkpoint continuity');
  const args = [checkedAt, stream, checkpoint.ownerEpoch, checkpoint.revision];
  const heartbeat = body === previousBody;
  if (!heartbeat) args.push(body);
  const result = await db.prepare(heartbeat ? statements.heartbeat : statements.transition)
    .bind(...args).run();
  return result.meta.changes === 1;
}

export async function transferOwner(db, stream, checkpoint) {
  validateFence(stream, checkpoint);
  if (checkpoint.revision === Number.MAX_SAFE_INTEGER || checkpoint.ownerEpoch === Number.MAX_SAFE_INTEGER)
    throw new Error('Checkpoint fence exhausted');
  const result = await db.prepare(statements.transfer)
    .bind(stream, checkpoint.ownerEpoch, checkpoint.revision).run();
  return result.meta.changes === 1;
}
