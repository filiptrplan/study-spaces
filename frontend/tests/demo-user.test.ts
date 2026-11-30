import { strict as assert } from 'node:assert';
import { test } from 'node:test';
import { isUserId, randomUserId } from '../src/domain/demoUser.ts';

test('random demo user ids are distinct v4 UUIDs', () => {
  const ids = new Set(Array.from({ length: 50 }, randomUserId));
  assert.equal(ids.size, 50);
  for (const id of ids) {
    assert.ok(isUserId(id));
    assert.equal(id[14], '4');
    assert.ok('89ab'.includes(id[19]));
  }
});

test('only UUIDs are accepted as demo user ids', () => {
  assert.ok(isUserId(' 00000000-0000-0000-0000-000000000001 '));
  assert.ok(!isUserId('alice'));
  assert.ok(!isUserId(''));
});
