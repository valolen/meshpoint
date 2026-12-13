// Run with: node --test tests/frontend/node_sort_stats_units.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../..');

function fixture() {
    const elements = new Map();
    const stored = new Map();
    const listeners = new Map();
    const add = id => {
        const el = { textContent: '', value: '', style: {}, events: {},
            addEventListener(type, fn) { this.events[type] = fn; } };
        elements.set(id, el);
        return el;
    };
    add('node-sort');
    add('stats-panel');
    for (const prefix of ['ss-direct', 'ss-mesh']) {
        for (const suffix of ['mi', 'unit', 'detail', 'bar']) add(`${prefix}-${suffix}`);
    }
    let display = {temperature_unit:'fahrenheit', distance_unit:'imperial', sidebar_custom_text:''};
    const window = {
        meshpointReadOnly: false,
        StatsChartHost: class {},
        addEventListener(type, fn) {
            if (!listeners.has(type)) listeners.set(type, []);
            listeners.get(type).push(fn);
        },
        dispatchEvent(event) { for (const fn of listeners.get(event.type) || []) fn(event); },
    };
    const context = vm.createContext({ window, console,
        fetch: async (url, opts) => {
            if (url === '/api/config/display') {
                if (opts?.method === 'PUT') display = {...display, ...JSON.parse(opts.body)};
                return {ok:true, json:async () => ({...display})};
            }
            return {ok:false};
        },
        CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } },
        localStorage: { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value), removeItem: key => stored.delete(key) },
        document: { getElementById: id => elements.get(id) || null,
            querySelectorAll: () => [], addEventListener() {} },
    });
    const load = file => vm.runInContext(fs.readFileSync(path.join(root, 'frontend/js', file), 'utf8'), context);
    return { context, window, elements, stored, load };
}

test('packet comparator sorts counts, missing values, favorites and hop filters', () => {
    const f = fixture();
    f.load('node_cards_sort.js');
    const sort = f.window.MeshpointNodeCardsSort;
    const nodes = [
        { node_id: 'zero', packet_count: 0, last_heard: '2026-09-12', hop_count: 0 },
        { node_id: 'older', packet_count: 9, last_heard: '2026-09-10', hop_count: 2 },
        { node_id: 'newer', packet_count: '9', last_heard: '2026-09-11', hop_count: 0 },
        { node_id: 'null', packet_count: null, last_heard: '2026-09-11', hop_count: 1 },
        { node_id: 'invalid', packet_count: 'bad', last_heard: '2026-09-10', hop_count: 0 },
        { node_id: 'most', packet_count: 20, last_heard: '2026-09-09', hop_count: 1 },
    ];
    const ids = items => Array.from(items, node => node.node_id);
    assert.deepEqual(ids(sort.applySort(nodes, 'packets')), ['most', 'newer', 'older', 'zero', 'null', 'invalid']);
    assert.deepEqual(ids(sort.applySort(nodes, 'packets', ['older'])), ['older', 'most', 'newer', 'zero', 'null', 'invalid']);
    assert.deepEqual(ids(sort.applySort(sort.applyFilter(nodes, 'direct'), 'packets')), ['newer', 'zero', 'invalid']);
    assert.deepEqual(ids(sort.applySort(sort.applyFilter(nodes, 'relayed'), 'packets')), ['most', 'older', 'null']);
    assert.equal(nodes[0].node_id, 'zero', 'sorting must not mutate the source list');
});

test('real script order accepts the dropdown change and restores packet sorting', () => {
    const f = fixture();
    const html = fs.readFileSync(path.join(root, 'frontend/index.html'), 'utf8');
    assert.ok(html.indexOf('js/node_cards_sort.js') < html.indexOf('js/node_cards.js'));
    assert.match(html, /<option value="packets">Sort: Packets<\/option>/);
    f.load('node_cards_sort.js');
    f.load('node_cards.js');
    const cards = vm.runInContext('new NodeCards("nodes", () => {})', f.context);
    let renders = 0;
    cards._render = () => renders++;
    f.elements.get('node-sort').events.change({ target: { value: 'packets' } });
    assert.equal(cards._sortBy, 'packets');
    assert.equal(renders, 1);
    assert.equal(f.stored.get('meshpoint.nodeCards.sortBy'), 'packets');
    const reloaded = vm.runInContext('new NodeCards("nodes", () => {})', f.context);
    assert.equal(reloaded._sortBy, 'packets');
    assert.equal(f.elements.get('node-sort').value, 'packets');
});

test('stats range values and labels follow confirmed server unit changes', async () => {
    const f = fixture();
    f.load('meshpoint_display_units.js');
    await f.window.MeshpointDisplayUnits.refresh();
    f.load('stats_tab.js');
    const stats = f.window.statsTab;
    stats._rendered = true;
    stats._updateRange({ farthest_direct: { miles: 1 } }, { miles: 10 });
    const text = id => f.elements.get(id).textContent;
    assert.equal(text('ss-direct-mi'), '1.0');
    assert.equal(text('ss-direct-unit'), 'mi');
    assert.equal(Number(text('ss-mesh-mi')), 10);
    const directBar = f.elements.get('ss-direct-bar').style.width;
    await f.window.MeshpointDisplayUnits.savePrefs({ distance: 'metric' });
    assert.equal(text('ss-direct-mi'), '1.6');
    assert.equal(text('ss-direct-unit'), 'km');
    assert.equal(text('ss-mesh-mi'), '16');
    assert.equal(text('ss-mesh-unit'), 'km');
    assert.equal(f.elements.get('ss-direct-bar').style.width, directBar);
    await f.window.MeshpointDisplayUnits.savePrefs({ distance: 'imperial' });
    assert.equal(text('ss-direct-unit'), 'mi');
    assert.equal(text('ss-direct-mi'), '1.0');
    stats._updateRange({ farthest_direct: { miles: 0.01 } }, { miles: null });
    assert.equal(text('ss-direct-mi'), '53');
    assert.equal(text('ss-direct-unit'), 'ft');
    assert.equal(text('ss-mesh-mi'), '--');
    await f.window.MeshpointDisplayUnits.savePrefs({ distance: 'metric' });
    assert.equal(text('ss-direct-mi'), '16');
    assert.equal(text('ss-direct-unit'), 'm');
    assert.equal(text('ss-mesh-unit'), 'km');
});


test('shared display settings remove legacy local units and apply sidebar text', async () => {
    const f = fixture();
    f.stored.set('meshpoint.displayUnits', '{"temperature":"celsius"}');
    f.load('meshpoint_display_units.js');
    assert.equal(f.stored.has('meshpoint.displayUnits'), false);
    const units = f.window.MeshpointDisplayUnits;
    assert.equal(await units.refresh(), true);
    assert.equal(await units.savePrefs({sidebar_custom_text:'AXON', temperature:'celsius'}), true);
    assert.equal(f.context.document.title, 'AXON');
    assert.equal(units.formatTemperature(10), '10.0°C');
    assert.equal(await units.savePrefs({sidebar_custom_text:''}), true);
    assert.equal(f.context.document.title, 'Meshpoint');
    f.window.meshpointReadOnly = true;
    assert.equal(await units.savePrefs({distance:'metric'}), false);
});


test('local card stays first even without an echoed DB row and ignores remote filters', () => {
    const f = fixture();
    f.load('node_cards_sort.js');
    f.load('node_cards.js');
    const cards = vm.runInContext('Object.create(NodeCards.prototype)', f.context);
    cards._localNodeId = '1234abcd';
    cards._localConfig = {long_name:'Local'};
    cards._device = {latitude:54, longitude:25};
    cards._nodes = [{node_id:'remote', long_name:'Remote', latest_hops:1}];
    cards._actions = {onViewOnMap() {}};
    cards._container = {innerHTML:'', querySelectorAll:() => []};
    cards._buildCard = n => n.node_id + ' ';
    for (const sort of ['name','last_heard','signal','hops','packets']) {
        cards._sortBy = sort;
        cards._filter = 'relayed';
        cards._searchQuery = 'remote';
        cards._render();
        assert.equal(cards._container.innerHTML, '1234abcd remote ');
    }
    cards._searchQuery = 'missing';
    cards._render();
    assert.equal(cards._container.innerHTML, '1234abcd ');
    const actions = cards._buildActions(cards._localCard(), 'meshtastic');
    assert.match(actions, /data-node-action="map"/);
    assert.doesNotMatch(actions, /data-node-action="(message|trace)"/);
    assert.equal(cards._nodes.length, 1);
});


test('local drawer exposes only Map and no self-directed requests', () => {
    const f = fixture();
    f.context.document.createElement = () => ({
        children: [], classList: {add() {}},
        appendChild(el) { this.children.push(el); },
        addEventListener() {}, setAttribute() {},
    });
    f.load('node_drawer.js');
    const drawer = vm.runInContext('new NodeDrawer("drawer", {isLocal: n => n.node_id === "1234abcd", onTraceroute() {}})', f.context);
    const local = drawer._buildActions({node_id:'1234abcd', has_position:true});
    assert.deepEqual(Array.from(local.children, b => b.children[0].textContent), ['Map']);
    assert.equal(drawer._buildActions({node_id:'1234abcd', has_position:false}).children.length, 0);
    const remote = drawer._buildActions({node_id:'1234abce', has_position:true});
    assert.deepEqual(Array.from(remote.children.filter(b => b.children.length), b => b.children[0].textContent),
        ['Message','Map','Traceroute','NodeInfo','Position']);
});


test('online-only filter retains local and recently heard nodes without deleting history', () => {
    const f = fixture();
    f.load('node_cards_sort.js');
    f.load('node_cards.js');
    const cards = vm.runInContext('Object.create(NodeCards.prototype)', f.context);
    cards._localNodeId = '1234abcd';
    cards._localConfig = {long_name:'Local'};
    cards._nodes = [
        {node_id:'recent', last_heard:new Date(Date.now()-60000).toISOString(), latest_hops:0},
        {node_id:'stale', last_heard:new Date(Date.now()-86400000).toISOString(), latest_hops:0},
        {node_id:'unknown', latest_hops:0},
    ];
    cards._container = {innerHTML:'', querySelectorAll:() => []};
    cards._buildCard = n => n.node_id + ' ';
    cards._sortBy = 'last_heard';
    cards._filter = 'direct';
    cards._onlineOnly = true;
    cards._render();
    assert.equal(cards._container.innerHTML, '1234abcd recent ');
    cards._onlineOnly = false;
    cards._render();
    assert.equal(cards._container.innerHTML, '1234abcd recent stale unknown ');
    assert.equal(cards._nodes.length, 3);
});


test('map and node list share online filtering and UTC age threshold', () => {
    const f = fixture();
    f.load('node_cards_sort.js');
    f.load('components/node_map.js');
    const helper = f.window.MeshpointNodeCardsSort;
    const map = vm.runInContext('Object.create(NodeMap.prototype)', f.context);
    const now = Date.now();
    const nodes = [
        {node_id:'recent', last_heard:new Date(now-60000).toISOString()},
        {node_id:'stale', last_heard:new Date(now-3*3600000).toISOString()},
        {node_id:'unknown'},
    ];
    const ids = xs => Array.from(xs, n => n.node_id);
    helper.setOnlineOnly(true);
    assert.deepEqual(ids(map._nodesForMapMarkers(nodes)), ['recent']);
    assert.deepEqual(ids(helper.applyOnlineFilter(nodes)), ['recent']);
    assert.equal(helper.isOnline(new Date(now-7200000).toISOString(), now), false);
    assert.equal(helper.isOnline(new Date(now-7199999).toISOString(), now), true);
    assert.equal(f.stored.get('meshpoint.nodeCards.onlineOnly'), 'true');
    helper.setOnlineOnly(false);
    assert.deepEqual(ids(map._nodesForMapMarkers(nodes)), ['recent','stale','unknown']);
    assert.equal(nodes.length, 3);
});
