import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import * as store from './confirmed-shadow-d1.mjs';

test('heartbeat, competing writer, ownership transfer and exact checkpoint readback', async () => {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(store.schema);
  const db = { prepare(sql) {
    const statement = sqlite.prepare(sql);
    return { bind(...args) {
      return {
        first: () => statement.get(...args),
        run: () => ({meta: statement.run(...args)})
      };
    }};
  }};
  const key = 'fixture';
  const initial = {version: 'confirmed-scenario-shadow-v1', startedAt: 90, checkedAt: 100,
    active: [], recent: [], profiles: {}, lastBars: {}, scenarios: 0, capacityRejected: 0, realOrders: false};
  assert.equal(await store.readCheckpoint(db, key), null);
  assert.equal(await store.initializeCheckpoint(db, key, initial), true);
  assert.equal(await store.initializeCheckpoint(db, key, initial), false);
  const first = await store.readCheckpoint(db, key);
  assert.equal(await store.persistTick(db, key, first, {...initial, checkedAt: 101}), true);
  assert.equal(await store.persistTick(db, key, first, {...initial, checkedAt: 102}), false);
  const second = await store.readCheckpoint(db, key);
  assert.equal(await store.persistTick(db, key, second, initial), false);
  assert.equal(await store.transferOwner(db, key, second), true);
  assert.equal(await store.persistTick(db, key, second, {...initial, checkedAt: 103}), false);
  const transferred = await store.readCheckpoint(db, key);
  const next = {...initial, checkedAt: 104, active: [{status: 'pending'}]};
  assert.equal(await store.persistTick(db, key, transferred, next), true);
  assert.deepEqual(await store.readCheckpoint(db, key), {stream: key, ownerEpoch: 2, revision: 4, state: next});
  sqlite.close();
});

test('invalid nested numeric values and omitted fields never reach a write', async () => {
  let prepares = 0;
  const db = { prepare() { prepares++; throw new Error('unexpected SQL'); }};
  const initial = {version: 'confirmed-scenario-shadow-v1', startedAt: 90, checkedAt: 100,
    active: [], recent: [], profiles: {}, lastBars: {}, scenarios: 0, capacityRejected: 0, realOrders: false};
  const checkpoint = {stream: 'fixture', ownerEpoch: 1, revision: 1, state: initial};
  for (const invalid of [NaN, Infinity, -Infinity, undefined, 2 ** 53, -(2 ** 53)]) {
    const candidate = {...initial, checkedAt: 101, active: [{netEur: invalid}]};
    await assert.rejects(store.initializeCheckpoint(db, 'fixture', candidate), /shadow checkpoint value/);
    await assert.rejects(store.persistTick(db, 'fixture', checkpoint, candidate), /shadow checkpoint value/);
  }
  assert.equal(prepares, 0);
});

test('incomplete or wrong-identity checkpoints cannot overwrite or initialize a stream', async () => {
  let prepares = 0;
  const db = { prepare() { prepares++; throw new Error('unexpected SQL'); }};
  const initial = {version: 'confirmed-scenario-shadow-v1', startedAt: 90, checkedAt: 100,
    active: [], recent: [], profiles: {}, lastBars: {}, scenarios: 0, capacityRejected: 0, realOrders: false};
  const checkpoint = {stream: 'fixture', ownerEpoch: 1, revision: 1, state: initial};
  const candidates = [
    {version: initial.version, checkedAt: 101},
    {...initial, checkedAt: 101, realOrders: true},
    {...initial, checkedAt: 101, startedAt: 102},
    {...initial, checkedAt: 101, active: {}},
    {...initial, checkedAt: 101, profiles: []},
    {...initial, checkedAt: 101, scenarios: -1},
    {...initial, checkedAt: 101, capacityRejected: 0.5},
  ];
  for (const candidate of candidates) {
    await assert.rejects(store.initializeCheckpoint(db, 'fixture', candidate), /Invalid shadow checkpoint/);
    await assert.rejects(store.persistTick(db, 'fixture', checkpoint, candidate), /Invalid shadow checkpoint/);
  }
  assert.equal(prepares, 0);
});

test('stream fence and immutable start/cumulative counters survive competing checkpoints', async () => {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(store.schema);
  const db = { prepare(sql) {
    const statement = sqlite.prepare(sql);
    return { bind(...args) { return {
      first: () => statement.get(...args),
      run: () => ({meta: statement.run(...args)})
    }; }};
  }};
  try {
    const initial = {version: 'confirmed-scenario-shadow-v1', startedAt: 90, checkedAt: 100,
      active: [], recent: [], profiles: {}, lastBars: {}, scenarios: 3, capacityRejected: 1, realOrders: false};
    const other = {...initial, startedAt: 95};
    assert.equal(await store.initializeCheckpoint(db, 'one', initial), true);
    assert.equal(await store.initializeCheckpoint(db, 'two', other), true);
    const first = await store.readCheckpoint(db, 'one');
    const second = await store.readCheckpoint(db, 'two');
    await assert.rejects(store.persistTick(db, 'two', first, {...initial, checkedAt: 101}), /stream checkpoint/);
    await assert.rejects(store.transferOwner(db, 'two', first), /stream checkpoint/);
    for (const candidate of [
      {...other, checkedAt: 101, startedAt: 96},
      {...other, checkedAt: 101, scenarios: 2},
      {...other, checkedAt: 101, capacityRejected: 0}
    ]) {
      await assert.rejects(store.persistTick(db, 'two', second, candidate), /checkpoint continuity/);
    }
    assert.deepEqual(await store.readCheckpoint(db, 'one'), first);
    assert.deepEqual(await store.readCheckpoint(db, 'two'), second);
    assert.equal(await store.persistTick(db, 'two', second, {...other, checkedAt: 102, scenarios: 4}), true);
    assert.equal((await store.readCheckpoint(db, 'two')).state.startedAt, 95);
  } finally { sqlite.close(); }
});

test('exhausted revision and owner epoch fail closed before SQL', async () => {
  let prepares = 0;
  const db = { prepare() { prepares++; throw new Error('unexpected SQL'); }};
  const state = {version: 'confirmed-scenario-shadow-v1', startedAt: 90, checkedAt: 100,
    active: [], recent: [], profiles: {}, lastBars: {}, scenarios: 0, capacityRejected: 0, realOrders: false};
  const max = Number.MAX_SAFE_INTEGER;
  const exhausted = {stream: 'fixture', ownerEpoch: 1, revision: max, state};
  await assert.rejects(store.persistTick(db, 'fixture', exhausted, {...state, checkedAt: 101}), /revision exhausted/);
  await assert.rejects(store.transferOwner(db, 'fixture', exhausted), /fence exhausted/);
  await assert.rejects(store.transferOwner(db, 'fixture', {...exhausted, ownerEpoch: max, revision: 1}), /fence exhausted/);
  assert.equal(prepares, 0);
});

test('unsafe nested integer on stored JSON is not accepted as a checkpoint', async () => {
  const state = {version: 'confirmed-scenario-shadow-v1', startedAt: 90,
    active: [{netEur: 9007199254740992}], recent: [], profiles: {}, lastBars: {},
    scenarios: 0, capacityRejected: 0, realOrders: false};
  const db = { prepare() { return { bind() { return { first() {
    return {owner_epoch: 1, revision: 1, checked_at: 100, payload: JSON.stringify(state)};
  } }; } }; } };
  await assert.rejects(store.readCheckpoint(db, 'fixture'), /shadow checkpoint value/);
});
