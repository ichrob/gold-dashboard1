import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {spawnSync} from 'node:child_process';
const here=path.dirname(fileURLToPath(import.meta.url));
const [sourceDir,paperDir]=process.argv.slice(2);
if(!sourceDir||!paperDir)throw Error('Pass the unpacked original bob-source-state and bob-classic-paper module directories.');
const spec=JSON.parse(await fs.readFile(path.join(here,'model-terms-late-evidence.patch.json'),'utf8'));
const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bob-terms-regression-'));
const sha=s=>createHash('sha256').update(s).digest('hex');
try {
  for(const [i,base] of spec.baselines.entries()){
    for(const [name,[before,after]] of Object.entries(base.modules)){
      if(i===1 && name!=='model-price-ledger.mjs')continue;
      const original=await fs.readFile(path.join(i===0?sourceDir:paperDir,name),'utf8');
      if(sha(original)!==before)throw Error('Original release mismatch in '+base.worker+'/'+name);
      const lines=original.match(/[^\n]*\n|[^\n]+$/g)??[];
      if(before!==after)for(const edit of [...spec.changes[name]].reverse()){
        if(lines.slice(edit.start,edit.end).join('')!==edit.old)throw Error('Patch conflict in '+name);
        lines.splice(edit.start,edit.end-edit.start,edit.new);
      }
      const changed=lines.join('');
      if(sha(changed)!==after)throw Error('Patched digest mismatch in '+name);
      await fs.writeFile(path.join(dir,name),changed);
      const check=spawnSync(process.execPath,['--check',path.join(dir,name)],{stdio:'inherit'});
      if(check.status!==0)throw Error('Syntax check failed in '+name);
    }
  }
  await fs.copyFile(path.join(here,'late-terms.test.mjs'),path.join(dir,'late-terms.test.mjs'));
  const run=spawnSync(process.execPath,['--test',path.join(dir,'late-terms.test.mjs')],{stdio:'inherit'});
  if(run.status!==0)throw Error('Recovery regression failed.');
} finally {await fs.rm(dir,{recursive:true,force:true});}
