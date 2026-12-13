const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
test('packet labels resolve by protocol and full ID; relay collisions are not guessed', () => {
    const ctx = vm.createContext({window:{}});
    vm.runInContext(fs.readFileSync(path.join(__dirname,'../../frontend/js/simple_packet_feed.js'),'utf8'),ctx);
    const feed = vm.runInContext('Object.create(SimplePacketFeed.prototype)',ctx);
    feed._nodeById = new Map();
    feed._nodeByLastByte = new Map();
    feed._render = () => {};
    feed.loadNodes([{node_id:'2b3c775f',short_name:'775F',long_name:'Axon 775f'},
        {node_id:'mc:12345f',protocol:'meshcore',short_name:'MC'}]);
    assert.equal(feed._nodeLabel('!2b3c775f','meshtastic',true),'Axon 775f');
    assert.equal(feed._nodeLabel('2b3c775f','meshtastic'),'775F (!775f)');
    assert.equal(feed._relayLabel(95,true),'Axon 775f (!2b3c775f)');
    feed.loadNodes([{node_id:'2b3c775f',short_name:'775F'}, {node_id:'1234565f',short_name:'Other'}]);
    assert.equal(feed._relayLabel(95),'0x5F (ambiguous)');
    assert.equal(feed._nodeLabel('ffffffff'),'BCAST');
});
