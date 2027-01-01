const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ctx = vm.createContext({window:{}});
vm.runInContext(fs.readFileSync('frontend/js/packet_detail_modal.js','utf8'),ctx);
const detail = ctx.window.PacketDetailModal;
const getOffset = packet => detail._rfRows(packet).find(row => row.key === 'Frequency offset')?.val;

test('offset is local RF metadata, with measured zero and correct sign', () => {
    const packet = {protocol:'meshtastic',capture_source:'concentrator',
        signal:{frequency_mhz:869.525,frequency_offset_hz:123}};
    assert.equal(getOffset(packet), '+123 Hz (below center)');
    packet.signal.frequency_offset_hz = -123;
    assert.equal(getOffset(packet), '-123 Hz (above center)');
    packet.signal.frequency_offset_hz = 0;
    assert.equal(getOffset(packet), '0 Hz');
    packet.signal.frequency_offset_hz = null;
    assert.equal(getOffset(packet), undefined);
    packet.capture_source = 'mqtt';
    packet.signal.frequency_offset_hz = 123;
    assert.equal(getOffset(packet), undefined);
    assert.equal(getOffset({protocol:'lorawan',capture_source:'concentrator',
        frequency_offset_hz:-999}), '-999 Hz (above center)');
});
