const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
    constructor(tag) { this.tag = tag; this.children = []; this.style = {}; this.listeners = {}; this.textContent=''; this.value=''; }
    append(...items) { for (const i of items) { i.parent = this; this.children.push(i); } }
    appendChild(i) { this.append(i); return i; }
    add(i) { this.append(i); if (!this.value) this.value=i.value; }
    setAttribute() {}
    addEventListener(event, fn) { this.listeners[event] = fn; }
    remove() { if (this.parent) this.parent.children = this.parent.children.filter(x => x !== this); }
    showModal() { this.open = true; }
    close() { this.open = false; this.listeners.close?.(); }
}
const code = fs.readFileSync(path.join(__dirname, '../../frontend/js/node_drawer.js'), 'utf8');
const dest = {node_id:'87654321', long_name:'Peer'};
function harness(kind='nodeinfo', outcome='response_received') {
    const body = new Element('body'), calls=[];
    const document = {body, createElement: tag => new Element(tag)};
    const reply = (v, ok=true) => ({ok, json:async()=>v});
    const context = vm.createContext({document, window:{}, URLSearchParams, Date,
        Option: class {constructor(text,value) { this.textContent=text; this.value=value; }},
        setTimeout: fn=>setImmediate(fn),
        fetch: async (url, opts) => {
            calls.push([url,opts]);
            if (url === '/api/messages/channels') return reply([
                {protocol:'meshtastic',channel:0,name:'LongFast'},
                {protocol:'meshtastic',channel:1,name:'Family'},
                {protocol:'meshcore',channel:0,name:'Public'},
            ]);
            if (url === '/api/config') return reply({transmit:{hop_limit:3}});
            if (url === '/api/messages/status') return reply({meshtastic:{discovery_enabled:true}});
            if (url.includes('/discovery/status/')) return reply({status:outcome, metadata_accepted:true});
            if (url.includes('/discovery/')) return reply({success:true,packet_id:'12345678'});
            throw Error(url);
        }});
    vm.runInContext(code+'\nthis.NodeDrawer = NodeDrawer;', context);
    const drawer = Object.create(context.NodeDrawer.prototype);
    drawer._isLocal = ()=>false;
    const promise = drawer._runDiscovery(dest,kind);
    const dialog = body.children[0];
    const [title, controls, status, actions] = dialog.children;
    const [channel,hops] = controls.children.map(x=>x.children[0]);
    const [close,send] = actions.children;
    return {body,calls,dialog,title,status,channel,hops,close,send,promise,drawer};
}
async function ready(send) {
    for(let i=0;i<20&&send.disabled;i++) await new Promise(resolve=>setImmediate(resolve));
    assert.equal(send.disabled,false);
}
for (const kind of ['nodeinfo','position']) {
    test(kind+' selects channel and hops then confirms correlated response',async()=>{
        const h=harness(kind);
        await ready(h.send);
        assert.equal(h.channel.children.length,2);
        assert.equal(h.hops.value,'3');
        h.channel.value='1';h.hops.value='0';h.send.onclick();
        await h.promise;
        assert.equal(h.status.textContent,'Response received');
        assert.equal(h.calls[3][0],'/api/messages/discovery/87654321/'+kind+'?channel=1&hop_limit=0');
        assert.equal(h.calls[3][1].method,'POST');
        assert.equal(h.calls[4][0],'/api/messages/discovery/status/12345678');
        h.dialog.close();
        assert.equal(h.body.children.length,0);
    });
}
test('cancel sends nothing',async()=>{
    const h=harness();
    await ready(h.send);h.dialog.close();await h.promise;
    assert.equal(h.calls.length,3);assert.equal(h.body.children.length,0);
});
test('timeout is not offline or delivery confirmation',async()=>{
    const h=harness('nodeinfo','timeout');
    await ready(h.send);h.send.onclick();await h.promise;
    assert.match(h.status.textContent,/Timeout.*does not mean it is offline/);
    h.dialog.close();
});
