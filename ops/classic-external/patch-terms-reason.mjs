export function termsCode(error){
    const codes=new Map([['terms daily limit','terms-limit'],['terms cooldown','terms-cooldown'],
      ['no current list','terms-no-list'],['awaiting verified list','terms-list-pending'],
      ['terms provenance','terms-provenance'],['terms list changed','terms-list-changed'],
      ['terms changed','terms-claim-changed'],['terms unavailable','terms-invalid'],
      ['no eligible terms','terms-no-eligible'],['source unavailable','terms-source'],
      ['source size','terms-size']]);
    return codes.get(error?.message)??'terms-other';
}
// Apply to the current Classic module only. No claims, retries or network calls.
export function patchTermsReason(source){
  const once=(a,b)=>{
    if(source.split(a).length!==2)throw Error('unexpected Classic source');
    source=source.replace(a,()=>b);
  };
  once("if(v.scope!=='model-price-terms-v1'", "if(v?.status==='no-current-list')throw Error('no current list');\n  if(v.scope!=='model-price-terms-v1'");
  once("throw Error('bounded terms refresh');","throw Error((old.attempts||0)>=3?'terms daily limit':'terms cooldown');");
  once("throw Error('terms unavailable');","throw Error(v.status==='no-eligible-terms'?'no eligible terms':v.listDigest!==head.listDigest?'terms list changed':'terms unavailable');");
  once("catch{return reply(scheduledTime,'waiting-terms',{},503);}",`catch(error){
    return reply(scheduledTime,'waiting-terms',{reason:(${termsCode.toString()})(error)},503);
  }`);
  return source;
}
