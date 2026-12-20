const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../frontend/js/rf_monitor.js'),'utf8');
const index=fs.readFileSync(path.join(__dirname,'../frontend/index.html'),'utf8');
function setup(viewer=false){
    const ids=new Map(),calls=[];
    const element=()=>({children:[],handlers:{},style:{},value:'',textContent:'',disabled:false,
        append(...items){this.children.push(...items)},replaceChildren(...items){this.children=items},
        insertCell(){const el=element();this.append(el);return el},
        addEventListener(type,cb){this.handlers[type]=cb},
        querySelectorAll(){return [{value:'LONG_FAST'}]}});
    const get=id=>{if(!ids.has(id))ids.set(id,element());return ids.get(id)};
    const window={meshpointReadOnly:viewer,confirm:()=>true};
    const rows=[{mode:'scan',if_chain:8,frequency_hz:868125000,bandwidth_khz:250,
        spreading_factor:11,sync_word:43,preset:'LONG_FAST',packets:3,seconds:60,last_rx:null,strongest_rssi:-58},
        {mode:'live',if_chain:2,frequency_hz:867900000,bandwidth_khz:125,
        spreading_factor:null,sync_word:43,preset:null,packets:0,seconds:120,last_rx:null,strongest_rssi:null}];
    get('rfm-hours').value='24';get('rfm-scan-frequencies').value='868.125, 869.525';get('rfm-scan-seconds').value='60';
    vm.runInNewContext(source,{window,AbortController,setTimeout:()=>1,clearTimeout:()=>{},
        document:{getElementById:get,createElement:element,createDocumentFragment:element,createTextNode:x=>x},
        fetch:async(url,options)=>{calls.push([url,options]);return {ok:true,json:async()=>options.method==='POST'?{scheduled:true}:{rows,scan_available:true,job:{}}}}});
    let route;window.bindRFMonitor({onRouteChange:cb=>route=cb});route('rf-monitor');
    return {get,calls,route};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
test('history renders zero observations, filters and schedules bounded scan',async()=>{
    const s=setup();await tick();
    assert.match(index,/data-route="rf-monitor"/);
    assert.equal(s.get('rfm-rows').children[0].children.length,2);
    assert.equal(s.get('rfm-chart').children[0].children.length,2);
    s.get('rfm-mode').value='scan';s.get('rfm-mode').handlers.change();
    assert.equal(s.get('rfm-rows').children[0].children.length,1);
    assert.equal(s.get('rfm-start').disabled,false);
    await s.get('rfm-scan-form').handlers.submit({preventDefault(){}});
    const post=s.calls.find(c=>c[1].method==='POST');
    assert.deepEqual(JSON.parse(post[1].body),{frequencies:[868.125,869.525],presets:['LONG_FAST'],seconds:60});
    assert.equal(s.get('rfm-start').disabled,true);
});
test('viewer has history but cannot launch scan',async()=>{
    const s=setup(true);await tick();
    assert.equal(s.get('rfm-scan-form').hidden,true);
    assert.equal(s.get('rfm-start').disabled,true);
    await s.get('rfm-scan-form').handlers.submit({preventDefault(){}});
    assert.equal(s.calls.length,1);
});
