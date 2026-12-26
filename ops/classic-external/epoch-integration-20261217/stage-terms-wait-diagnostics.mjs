// Staging only. Preserve the existing wait and fail-closed behavior.
// Review on 18 Dec 2026, case #2310 / PR #2681.
// Active Source V137 selects the last complete owner list and marks carriedList;
// it still requires current issuer evidence. Do not force a DEGIRO re-import.
// Active model ledger collapses all terms errors to the same wait status.
// This optional local transform preserves status, HTTP code and provider/SQL calls.
// It never logs original exception text. The private metadata lookup's exact
// no-current-list envelope lacks day/digest by design; classify it separately.
// Before activation pin current revisions, verify downstream accepts 'reason',
// and test natural receipts. Not a campaign cutover or a billing repair.
// Keep EMA original handoff independently verified; no all-family approval.
const classicTermsWaitReasons = new Map([
  ['terms provenance', 'terms-provenance'],
  ['no current list', 'terms-list-unavailable'],
  ['awaiting verified list', 'terms-list-in-progress'],
  ['bounded terms refresh', 'terms-refresh-budget'],
  ['terms unavailable', 'terms-refresh-not-verified'],
  ['terms changed', 'terms-claim-changed'],
]);

export function classicTermsWaitReason(error) {
  return classicTermsWaitReasons.get(error?.message) ?? 'terms-source-unavailable';
}

export function stageClassicTermsDiagnostics(source) {
  const old = "  catch{return reply(scheduledTime,'waiting-terms',{},503);}";
  if (source.split(old).length !== 2 || source.includes('classicTermsWaitReason'))
    throw new Error('unexpected Classic terms baseline');
  const routeAnchor = "  if(v.scope!=='model-price-terms-v1'||v.modelOnly!==true||v.executable!==false||v.realOrders!==false||\n     v.day!==day.format(Date.now())||!validSha(v.listDigest))throw Error('terms provenance');";
  if (source.split(routeAnchor).length !== 2)
    throw new Error('unexpected Classic terms source baseline');
  const confirmedMissingList = "  if(!refresh && v && v.status==='no-current-list' && v.scope==='model-price-terms-v1' &&\n     v.modelOnly===true && v.executable===false && v.realOrders===false &&\n     Object.keys(v).length===5)throw Error('no current list');";
  return source.replace(routeAnchor, confirmedMissingList + '\n' + routeAnchor).replace(old,
    "  catch(error){return reply(scheduledTime,'waiting-terms',{reason:classicTermsWaitReason(error)},503);}")
    + '\n' + classicTermsWaitReason.toString()
    + '\nconst classicTermsWaitReasons=new Map(' + JSON.stringify([...classicTermsWaitReasons]) + ');\n';
}
