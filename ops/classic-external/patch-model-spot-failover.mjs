// Review-only patch for an already deployed private Cloudflare JS module.
// Copy the exact management-exported paper-input.mjs into a local scratch
// directory. Run this helper with original and new destination paths, then
// run the companion synthetic regression in that scratch directory.
// No network, cloud API, deployment, new schedule, order or ledger access.
// Never use an old repository version as the live source baseline.
import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
const BEFORE='2c71a315e245bdf8ee447a7f90dfb463d4ebd9095b3e64c604180ca8a2289be9';
const AFTER='14df18ec215038a11835c839d9149d1521ac32ee8fee903484c7184367719ecc';
const hash=s=>createHash('sha256').update(s).digest('hex');
export function patch(source){
  if(typeof source!=='string'||hash(source)!==BEFORE)throw Error('original exact SHA mismatch');
  const replacements=[
    [":aligned?[[quoteUrl,parsePaperSpot],[secondaryQuoteUrl,parsePaperSpot],[modelBackup,spotParser(modelBackup)]]:",":aligned?[[quoteUrl,parsePaperSpot],[modelBackup,spotParser(modelBackup)],[secondaryQuoteUrl,parsePaperSpot]]:"],
    ["let lastError=null,usedPreviousSpot=false;","let lastError=null,usedPreviousSpot=false,sawUnmatchedOriginal=false;"],
    ["if(!held){if(cacheSlot==='early')continue;if(lastError)throw lastError;break;}","if(!held){if(cacheSlot==='early')continue;if(aligned&&sawUnmatchedOriginal)throw Error('model-spot-fx-not-aligned');if(lastError)throw lastError;break;}"],
    ["if(matchedFxAt===null)continue;","if(matchedFxAt===null){sawUnmatchedOriginal=true;continue;}"]
  ];
  for(const [from,to] of replacements){
    if(source.split(from).length!==2)throw Error('exact patch context mismatch');
    source=source.replace(from,to);
  }
  if(hash(source)!==AFTER)throw Error('candidate SHA mismatch');
  return source;
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  if(process.env.RENDER||process.env.RENDER_SERVICE_ID)throw Error('Render forbidden');
  if(process.argv.length!==4)throw Error('usage: node patch-model-spot-failover.mjs original.mjs paper-input-live.mjs');
  const bytes=await readFile(process.argv[2]);
  const source=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
  if(hash(bytes)!==BEFORE)throw Error('original byte hash mismatch');
  await writeFile(process.argv[3],patch(source),{flag:'wx'});
  console.log('Exact candidate '+AFTER);
}
