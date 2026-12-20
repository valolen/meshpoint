const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

test('primary gateway PSK is editable and masked, primary remains enabled', () => {
    const context = { window: {} };
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../frontend/js/configuration/channels_card.js'), 'utf8'), context);
    const card = new context.window.ChannelsConfigCard({});
    card._esc = value => value;
    card._mqttCells = () => '';
    for (const native of [false, true]) {
        card._nativeRadio = native;
        const row = card._rowHtml({index: 0, name: 'LongFast', psk_b64: 'AQ==', enabled: true});
        assert.match(row, /data-field="psk_b64"\s+type="password" value="AQ=="/);
        assert.match(row, /ch-table__reveal/);
        assert.doesNotMatch(row, /data-field="enabled"/);
    }
});
