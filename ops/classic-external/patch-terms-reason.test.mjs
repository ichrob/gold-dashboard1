import {patchTermsReason,termsCode} from './patch-terms-reason.mjs';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('./model-price-ledger.mjs',import.meta.url),'utf8');
const out=patchTermsReason(source);
assert.throws(()=>patchTermsReason(out));
assert.throws(()=>patchTermsReason(source+source));
for(const marker of ['storage.sql.exec','await termsSource','fetch(','transactionSync('])
  assert.equal(out.split(marker).length,source.split(marker).length);
assert.ok(out.includes("return reply(scheduledTime,'waiting-terms',{reason:("+termsCode.toString()+")(error)},503);"));
for(const [message,reason] of [['terms daily limit','terms-limit'],['terms cooldown','terms-cooldown'],['terms provenance','terms-provenance'],['private untrusted text','terms-other'],['no eligible terms','terms-no-eligible'],['terms list changed','terms-list-changed']]){
 assert.equal(termsCode(Error(message)),reason);
}
