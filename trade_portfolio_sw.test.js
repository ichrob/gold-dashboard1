const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const sw=fs.readFileSync(path.join(__dirname,'sw.js'),'utf8');

async function push(preferences, changes={}, closed=false) {
    const shown=[],handlers={};
    const context={
        self:{addEventListener:(name,handler)=>handlers[name]=handler,location:{origin:'https://fixture.invalid'},
              registration:{showNotification:async(title,options)=>shown.push({title,options})}},
        caches:{open:async()=>({match:async key=>key==='/__bob_push_preferences__'?{json:async()=>preferences}:
                 closed&&key==='/__bob_closed_trade__/two'?{}:undefined})},
        console,Date,URL,Response
    };
    vm.runInNewContext(sw,context);
    const data={kind:'trade',eventKind:'stop-near',tradeId:'two',journalManaged:true,portfolioManaged:true,
                portfolioAnchor:'one',expiresAt:Date.now()+60000,...changes};
    let done;
    handlers.push({data:{json:()=>({title:'fixture',body:'model only',tag:'bob-portfolio-trade-'+'a'.repeat(32),data})},
        waitUntil:p=>{done=p;}});
    await done;
    return shown;
}

test('secondary journal alert passes with the matching active anchor',async()=>{
    const shown=await push({trade:true,activeTrade:true,tradeId:'one'});
    assert.equal(shown.length,1);assert.equal(shown[0].options.data.tradeId,'two');
    assert.equal(shown[0].options.data.portfolioManaged,true);
});
test('idle opted-in device accepts only the idle anchor',async()=>{
    assert.equal((await push({trade:true,activeTrade:false,tradeId:null},{portfolioAnchor:null})).length,1);
    assert.equal((await push({trade:true,activeTrade:false,tradeId:null})).length,0);
});
test('opt-out, stale anchor, ordinary mismatched and expired alerts stay blocked',async()=>{
    assert.equal((await push({trade:false,activeTrade:true,tradeId:'one'})).length,0);
    assert.equal((await push({trade:true,activeTrade:true,tradeId:'manual'})).length,0);
    assert.equal((await push({trade:true,activeTrade:true,tradeId:'one'},{portfolioManaged:false})).length,0);
    assert.equal((await push({trade:true,activeTrade:true,tradeId:'one'},{journalManaged:false})).length,0);
    assert.equal((await push({trade:true,activeTrade:true,tradeId:'one'},{expiresAt:Date.now()-1})).length,0);
    assert.equal((await push({trade:true,activeTrade:true,tradeId:'one'},{},true)).length,0);
});
