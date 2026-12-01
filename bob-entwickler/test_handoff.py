"""Check the actual browser handoff code with Node's isolated VM."""
import json
import shutil
import subprocess
import unittest
import app

@unittest.skipUnless(shutil.which("node"), "Node not available")
class HandoffTests(unittest.TestCase):
    def test_browser_import_and_no_automatic_execution(self):
        marker="function importLocalTask(){"
        start=app.PAGE.index(marker)
        end=app.PAGE.index("importLocalTask();",start)+len("importLocalTask();")
        source=app.PAGE[start:end]
        script=r"""
const vm=require('node:vm'), assert=require('node:assert/strict');
const source=JSON.parse(process.argv[1]);
function run(hash){
  const nodes={task:{value:''},path:{value:'old.py'},output:{textContent:''}};
  let cleared=null;
  const scope={
    $:id=>nodes[id],
    location:{hash,pathname:'/',search:''},
    history:{replaceState:(state,title,url)=>{cleared=url}},
    fetch:()=>{throw Error('Unexpected network execution')}
  };
  vm.runInNewContext(source,scope);
  return {nodes,cleared};
}
const text='Prüfe Bericht & ÄÖÜ + # und %';
let r=run('#task='+encodeURIComponent(text));
assert.equal(r.nodes.task.value,text);
assert.equal(r.nodes.path.value,'');
assert.equal(r.cleared,'/');
assert.match(r.nodes.output.textContent,/übernommen/);
for(const hash of ['#task=%ZZ','#task='+encodeURIComponent('x'.repeat(6001)),'#task=']){
  r=run(hash);
  assert.equal(r.nodes.task.value,'');
  assert.equal(r.cleared,'/');
}
r=run('#other');
assert.equal(r.cleared,null);
"""
        subprocess.run(["node","-e",script,json.dumps(source)],check=True,capture_output=True,text=True)

if __name__=="__main__":
    unittest.main()
