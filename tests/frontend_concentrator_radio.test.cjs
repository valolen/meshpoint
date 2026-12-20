const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'frontend/js/concentrator_channels.js'), 'utf8');
const index = fs.readFileSync(path.join(root, 'frontend/index.html'), 'utf8');
const radio = fs.readFileSync(path.join(root, 'frontend/js/radio_settings.js'), 'utf8');

function setup() {
    const ids = new Map(), calls = [], events = {};
    let recovery = false, channelError = false, route;
    const element = () => ({
        children: [], handlers: {}, textContent: '', disabled: false, value: 'dual', hidden: false,
        append(...items) { this.children.push(...items); },
        replaceChildren(...items) { this.children = items; },
        insertCell() { const n = element(); this.append(n); return n; },
        addEventListener(type, cb) { this.handlers[type] = cb; }
    });
    const get = id => { if (!ids.has(id)) ids.set(id, element()); return ids.get(id); };
    const window = {
        PlatformContext: { isNodePlatform: c => !!c.node },
        addEventListener: (type, cb) => { events[type] = cb; },
        bindRecoverySettings: () => { window.recoveryBound = true; },
        confirm: () => { throw Error('Unexpected switch'); }
    };
    const snapshot = {started:true, dual_sync:true, multichannel_rx:true, service_syncword:0x2b, rf_centers_hz:[869450000,868300000],
        channels:Array.from({length:9},(_,i)=>({if_chain:i,enabled:true,rf_chain:0,frequency_hz:869525000,bandwidth_khz:i===8?250:125,spreading_factor:11,packets:i===8?42:0,last_rx:i===8?"2026-12-20T10:00:00+00:00":null}))};
    vm.runInNewContext(source, {
        window, AbortController, setTimeout, Event, document: {getElementById:get, createElement:element, createDocumentFragment:element, createTextNode: x=>x},
        fetch: async (url, opts) => {
            calls.push([url, opts]);
            assert.notEqual(opts.method, 'POST');
            if(url.endsWith('/channels')) return {ok:!channelError,status:503,json:async()=>snapshot};
            assert.ok(url.endsWith('/hal-variants'));
            return {ok:true,json:async()=>({active:'dual',selected:'dual',switch_available:true,recovery_lora:recovery,variants:{single:{present:true},dual:{present:true}}})};
        }
    });
    window.bindConcentratorChannels({onRouteChange:cb=>{route=cb;}});
    window.bindConcentratorDiagnostics();
    return {get,window,calls,events,route, setRecovery:v=>{recovery=v;}, setChannelError:v=>{channelError=v;}};
}
const tick = () => new Promise(resolve => setImmediate(resolve));
test('diagnostics follow radio config; HAL and Recovery remain in Configuration', () => {
    assert.match(radio, /id="r-card-config"><\/div>\s*<!--[^]*?-->\s*<div id="r-card-concentrator" hidden>/);
    assert.match(radio, /<details class="r-card r-concentrator-diagnostics">/);
    for(const id of ['concentrator-refresh','concentrator-status','concentrator-summary','concentrator-rows']) {
        assert.ok(radio.includes('id="'+id+'"')); assert.ok(!index.includes('id="'+id+'"'));
    }
    const section=index.split('data-section="configuration/concentrator"')[1].split('</section>')[0];
    for(const id of ['concentrator-hal-refresh','concentrator-hal-mode','concentrator-hal-save','recovery-panel']) assert.ok(section.includes('id="'+id+'"'));
});
test('Radio reads only channels, renders all 9 IFs, refresh works; node platform hidden', async () => {
    const s=setup(); s.route('radio'); await s.window.refreshConcentratorDiagnostics({});
    assert.equal(s.get('r-card-concentrator').hidden,false);
    assert.equal(s.get('concentrator-overview').textContent,'9 of 9 receivers active');
    assert.equal(s.get('concentrator-rows').children[0].children.length,9);
    assert.equal(s.get('concentrator-summary').children[0].children.length,8);
    const rows=s.get('concentrator-rows').children[0].children;
    assert.equal(rows[8].children[9].textContent,42);
    assert.notEqual(rows[8].children[10].textContent,'Never');
    assert.equal(rows[0].children[9].textContent,0);
    assert.equal(rows[0].children[10].textContent,'Never');
    assert.ok(radio.includes('<th>Packets</th><th>Last RX</th>'));
    await s.get('concentrator-refresh').handlers.click();
    assert.deepEqual(s.calls.map(x=>x[0]),['/api/concentrator/channels','/api/concentrator/channels']);
    await s.window.refreshConcentratorDiagnostics({node:true});
    assert.equal(s.get('r-card-concentrator').hidden,true);
    assert.equal(s.calls.length,2);
});
test('HAL and Recovery controls load independently of diagnostic failure', async () => {
    const s=setup();s.route('radio');s.setChannelError(true);await s.window.refreshConcentratorDiagnostics({});
    assert.equal(s.get('concentrator-overview').textContent,'Unavailable');
    s.route('configuration/concentrator');await tick();
    assert.equal(s.window.recoveryBound,true);
    assert.equal(s.get('concentrator-hal-active').textContent,'Dual Sync');
    assert.equal(s.get('concentrator-hal-mode').disabled,false);
    s.get('concentrator-hal-mode').value='single';s.get('concentrator-hal-mode').handlers.change();
    assert.equal(s.get('concentrator-hal-save').disabled,false);
    s.setRecovery(true);await s.events['recovery-settings-saved']();
    assert.equal(s.get('concentrator-hal-mode').disabled,true);
    assert.equal(s.get('concentrator-hal-save').disabled,true);
    assert.deepEqual(s.calls.map(x=>x[0]),['/api/concentrator/channels','/api/concentrator/hal-variants','/api/concentrator/hal-variants']);
    await s.window.refreshConcentratorDiagnostics({});
    assert.equal(s.calls.length,3);
});

test('wide Radio layout groups status and radio details independently without duplicating cards', () => {
    const css = fs.readFileSync(path.join(root, 'frontend/css/radio.css'), 'utf8');
    assert.match(radio, /r-radio-column--status[^]*?id="r-card-status"[^]*?id="r-card-identity"[^]*?id="r-card-nodeinfo"[^]*?id="r-card-companion"[^]*?r-radio-column--radio[^]*?id="r-card-config"[^]*?id="r-card-concentrator"[^]*?id="r-card-channels"/);
    for(const id of ['status','identity','config','concentrator','nodeinfo','channels','companion']) {
        assert.equal(radio.split('id="r-card-'+id+'"').length,2);
    }
    assert.match(css, /@container \(min-width: 1240px\)/);
    assert.match(css, /grid-template-columns: minmax\(320px, 1fr\) minmax\(0, 2fr\)/);
    assert.match(css, /\.r-radio-column \{ display: contents; \}/);
});
