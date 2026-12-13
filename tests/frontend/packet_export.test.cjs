const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ctx = vm.createContext({window:{}});
vm.runInContext(fs.readFileSync('frontend/js/packet_detail_modal.js','utf8'),ctx);
const modal = ctx.window.PacketDetailModal;
test('exports original packet and separate display labels without mutation', () => {
    const packet = {protocol:'meshtastic',packet_id:'abc123',source_id:'12345678',
        destination_id:'ffffffff',relay_node:95,decoded_payload:{text:'example'},via_mqtt:true};
    const before = JSON.stringify(packet);
    const parsed = JSON.parse(modal._exportJson(packet,{formatNodeId:id=>'Node '+id,formatRelay:()=> 'Relay (inferred)'}));
    assert.deepEqual(parsed.packet,packet);
    assert.equal(parsed.display_labels.source,'Node 12345678');
    assert.equal(parsed.display_labels.relay_inferred,'Relay (inferred)');
    assert.equal(JSON.stringify(packet),before);
    assert.equal(modal._exportFilename(packet),'meshtastic_abc123.json');
});
test('LoRaWAN export preserves raw PHY HEX and does not invent mesh labels', () => {
    const packet={protocol:'lorawan',packet_id:'lw:42',raw_hex:'00AABB',header:{mic_verified:false}};
    const parsed=JSON.parse(modal._exportJson(packet,{formatNodeId:()=> 'wrong'}));
    assert.deepEqual(parsed.packet,packet);
    assert.deepEqual(parsed.display_labels,{});
    assert.equal(modal._exportFilename(packet),'lorawan_lw_42.json');
});
test('filename excludes path separators',()=>{
    assert.equal(modal._exportFilename({protocol:'../x',packet_id:'a/b'}),'___x_a_b.json');
});
