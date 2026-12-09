"""Exercise the shipped history UI after a fresh page load, without a model call."""
import json
import shutil
import subprocess
import unittest

import app


@unittest.skipUnless(shutil.which("node"), "Node not available")
class ActivityUITests(unittest.TestCase):
    def test_reload_lists_receipt_and_an_authed_read_restores_plain_text(self):
        start = app.PAGE.index("async function api(path,data)")
        end = app.PAGE.index("async function refresh(){", start)
        source = app.PAGE[start:end]
        script = r"""
const vm=require('node:vm'), assert=require('node:assert/strict');
const source=JSON.parse(process.argv[1]);
class Element {
  constructor(){this.children=[];this.textContent='';this.hidden=false;this.scrolled=false}
  append(...nodes){this.children.push(...nodes)}
  replaceChildren(){this.children=[]}
  scrollIntoView(){this.scrolled=true}
  set innerHTML(value){throw Error('History must not interpret stored HTML')}
}
const nodes=Object.fromEntries(['output','copydiff','requestReceipt','activityHistory','activityState','activityRuns'].map(id=>[id,new Element()]));
const id='a'.repeat(32), requests=[];
const receipt={id,kind:'plan',status:'succeeded',created:'2026-12-09T13:00:00+00:00',updated:'2026-12-09T13:01:00+00:00',task:'Prüfe das Modul',path:'module.py',result:{plan:'Gespeicherte Antwort\n<script>unsafe()</script>'}};
const scope={
  $:name=>nodes[name], key:'test-session-key',
  document:{createElement:()=>new Element()},
  draftButton:(parent,label,callback)=>parent.append({label,callback}),
  fetch:async(path,options)=>{
    requests.push({path,options});
    assert.equal(options.headers['X-Bob-Key'],'test-session-key');
    if(path==='/api/activity')return {ok:true,json:async()=>[receipt]};
    assert.equal(path,'/api/activity/get');
    assert.equal(options.method,'POST');
    assert.deepEqual(JSON.parse(options.body),{id});
    return {ok:true,json:async()=>receipt};
  }
};
(async()=>{
  vm.runInNewContext(source,scope);
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(requests.length,1);
  assert.equal(nodes.activityRuns.children.length,1);
  assert.match(nodes.activityState.textContent,/1 letzte lokale Aufrufe/);
  const button=nodes.activityRuns.children[0].children.find(x=>x.label==='Ansehen');
  assert.ok(button);
  await button.callback();
  assert.equal(requests.length,2);
  assert.match(nodes.output.textContent,/Gespeicherte Antwort\n<script>unsafe\(\)<\/script>/);
  assert.ok(nodes.output.textContent.includes('\n\nKennung: '+id));
  assert.equal(nodes.output.scrolled,true);
  assert.equal(nodes.copydiff.hidden,true);
  assert.match(nodes.requestReceipt.textContent,/Gespeicherter Eintrag/);
})().catch(error=>{console.error(error);process.exitCode=1});
"""
        subprocess.run(["node", "-e", script, json.dumps(source)],
                       check=True, capture_output=True, text=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
