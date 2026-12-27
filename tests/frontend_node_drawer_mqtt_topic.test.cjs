const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const ctx = vm.createContext({ window: {} });
vm.runInContext(
    fs.readFileSync(path.join(__dirname, '../frontend/js/node_drawer.js'), 'utf8') +
        '\nthis.Drawer = NodeDrawer;',
    ctx
);

function rowsFor(source, topic) {
    const drawer = Object.create(ctx.Drawer.prototype);
    drawer._buildSection = (_, rows) => rows;
    return drawer._buildInfoSection({
        node_id: '12345678', latest_capture_source: source, latest_mqtt_topic: topic
    });
}

test('MQTT topic displays the exact received topic', () => {
    const topic = 'msh/UA_433/2/e/LongFast/!12345678';
    assert.equal(rowsFor('mqtt', topic).find(r => r[0] === 'MQTT topic')[1], topic);
});

test('missing historical topic is not guessed', () => {
    assert.equal(rowsFor('mqtt').find(r => r[0] === 'MQTT topic')[1], 'Not recorded');
});

test('RF origin does not display an old MQTT topic', () => {
    assert.ok(!rowsFor('concentrator', 'msh/EU_868/2/e/LongFast/!12345678')
        .some(r => r[0] === 'MQTT topic'));
});
