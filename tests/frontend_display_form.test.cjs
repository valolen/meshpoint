const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
test('display form saves all three fields together and preserves drafts on refresh or failure', async () => {
    const field = value => ({value, checked:false, disabled:false, dataset:{}, events:{},
        addEventListener(name, fn) {this.events[name]=fn;}});
    const text=field(''), button=field(''), status=field('');
    const temp=[field('celsius'),field('fahrenheit')], dist=[field('metric'),field('imperial')];
    const root={querySelector:s=>({'[data-sidebar-custom-text]':text,'[data-sidebar-save]':button,'[data-display-units-status]':status}[s]),
        querySelectorAll:s=>s==='[data-display-temp]'?temp:dist};
    let prefs={sidebar_custom_text:'Original',temperature:'celsius',distance:'metric'}, refresh, fail=true;
    const calls=[];
    const window={meshpointReadOnly:false,MeshpointDisplayUnits:{getPrefs:()=>prefs,isLoaded:()=>true,onChange:fn=>{refresh=fn;},
        savePrefs:async next=>{calls.push(JSON.parse(JSON.stringify(next)));if(fail)return false;prefs={...next};refresh();return true;}}};
    vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../frontend/js/settings/meshpoint_display_form.js'),'utf8'),{window});
    new window.MeshpointDisplayForm(root);
    text.value='AXM1';text.events.input();
    temp[0].checked=false;temp[1].checked=true;temp[1].events.change();
    dist[0].checked=false;dist[1].checked=true;dist[1].events.change();
    refresh();
    assert.equal(calls.length,0);
    assert.equal(text.value,'AXM1');
    assert.equal(temp[1].checked,true);
    await button.events.click();
    assert.deepEqual(calls,[{sidebar_custom_text:'AXM1',temperature:'fahrenheit',distance:'imperial'}]);
    assert.equal(status.dataset.kind,'error');
    assert.equal(text.value,'AXM1');
    fail=false;await button.events.click();
    assert.equal(status.dataset.kind,'success');
    assert.equal(calls.length,2);
});
