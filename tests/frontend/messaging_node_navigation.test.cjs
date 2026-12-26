const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const src = p => fs.readFileSync(path.join(__dirname, '../../frontend/js', p), 'utf8');

function fixture() {
    const ctx = vm.createContext({window: {}});
    vm.runInContext(src('node_cards.js') + '\n' + src('messaging_chat.js') + '\n' + src('messaging.js'), ctx);
    const cards = vm.runInContext('Object.create(NodeCards.prototype)', ctx);
    cards._localNodeId = 'eb3819c6';
    cards._localConfig = {long_name:'Local AXON'};
    const remote = {node_id: '3063f249', protocol:'meshtastic', long_name:'AXU1', has_position:false};
    const meshcore = {node_id: 'mc:abc123', protocol:'meshcore', long_name:'MC node'};
    cards._nodes = [remote, meshcore];
    const events = [];
    const navigation = {resolve: (id, proto) => cards._findNavigationNode(id, proto), open: node => events.push(node)};
    const chat = vm.runInContext('Object.create(MessagingChat.prototype)', ctx);
    chat._conversationGeneration = 0;
    chat._nodeOpenRequest = 0;
    chat._esc = str => String(str || '').replaceAll('&', '&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
    chat.setNodeNavigation(navigation);
    return {ctx, chat, cards, events, navigation, remote, meshcore};
}

const received = (extra={}) => ({direction:'received', node_id:'broadcast:meshtastic:1',
    node_name:'AXU1', source_id:'!3063f249', protocol:'meshtastic', ...extra});

test('channel messages link the real sender, not the conversation, and escape captions', () => {
    const {chat} = fixture();
    const html = chat._buildSenderHtml(received({node_name:'<AXU1>'}));
    assert.match(html, /<button type="button"[^>]+data-node-id="3063f249"[^>]+data-node-protocol="meshtastic"/);
    assert.match(html, /&lt;AXU1&gt;/);
    for (const id of ['ffffffff','00000000','775f','broadcast:meshtastic:1','mc:ab12','x" onclick="bad',null]) {
        assert.doesNotMatch(chat._buildSenderHtml(received({source_id:id})), /data-node-id|<button/);
    }
    assert.equal(chat._buildSenderHtml(received({direction:'sent'})), '');
    assert.match(chat._buildSenderHtml(received({node_id:'mc:abc123',protocol:'meshcore'})), /data-node-id="mc:abc123"/);
});

test('sender and DM header handlers open the exact same drawer object as map navigation', async () => {
    const {chat, events, remote, meshcore} = fixture();
    const elements = new Map();
    function makeElement() {
        return {listeners:{}, classList:{add(){},remove(){}}, disabled:false,
            addEventListener(name, fn){this.listeners[name]=fn;}};
    }
    const root = {classList:{add(){}}, querySelector(name) {
        if (!elements.has(name)) elements.set(name, makeElement());
        return elements.get(name);
    }};
    chat._container = root;
    chat._renderEmptyState = () => {};
    chat._setupPaths = () => {};
    chat._build();
    const sender = {dataset:{nodeId:'3063f249',nodeProtocol:'meshtastic'}};
    chat._messagesEl.listeners.click({target:{closest:()=>sender}});
    assert.equal(events[0], remote);
    chat._conversation = {node_id:'mc:abc123',protocol:'meshcore'};
    chat._headerName.listeners.click();
    assert.equal(events[1], meshcore);
    chat._conversation = {node_id:'broadcast:meshtastic:1',protocol:'meshtastic'};
    chat._headerName.listeners.click();
    assert.equal(events.length, 2);
    assert.equal(await chat._openNode('eb3819c6','meshtastic'), true);
    assert.equal(events[2].long_name,'Local AXON');
});

test('newly arrived MQTT node can be looked up before roster refresh; invalid and stale clicks ignored', async () => {
    const {chat, events, navigation, remote} = fixture();
    const fresh = {node_id:'12345678',protocol:'meshtastic'};
    let calls=0;
    navigation.lookup = async (id,proto) => {calls++; assert.equal(id,'12345678'); assert.equal(proto,'meshtastic'); return fresh;};
    assert.equal(await chat._openNode('!12345678','meshtastic'),true);
    assert.equal(events[0],fresh);
    assert.equal(await chat._openNode('ffffffff','meshtastic'),false);
    assert.equal(calls,1);
    let resolve;
    navigation.lookup = () => new Promise(r=>{resolve=r;});
    const pending = chat._openNode('12345678','meshtastic');
    await chat._openNode('3063f249','meshtastic');
    resolve(fresh);
    assert.equal(await pending,false);
    assert.equal(events[1],remote);
    assert.equal(events.length,2);
    navigation.lookup = async()=>null;
    const trigger = {classList:{remove(){}},disabled:false};
    assert.equal(await chat._openNode('12345678','meshtastic',trigger),false);
    assert.equal(trigger.disabled,true);
    assert.equal(trigger.title,'Node not available');
});

test('panel accepts navigation before and after the chat initializes', () => {
    const {ctx, navigation} = fixture();
    const panel = ctx.window.messagingPanel;
    panel.setNodeNavigation(navigation);
    assert.equal(panel._nodeNavigation,navigation);
    let bound;
    panel._chat = {setNodeNavigation: value=>{bound=value;}};
    panel.setNodeNavigation(navigation);
    assert.equal(bound,navigation);
    assert.match(src('messaging.js'), /this\._chat\.setNodeNavigation\(this\._nodeNavigation\)/);
    assert.doesNotMatch(src('messaging_chat.js'), /window\.nodeDrawer/);
});
