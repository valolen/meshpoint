const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(
    path.join(__dirname, '../../frontend/js/configuration/mqtt_card.js'),
    'utf8',
);
const context = { window: {} };
vm.runInNewContext(source, context);

function previewCard(channels) {
    const card = new context.window.MqttConfigCard({});
    card._channels = { value: channels };
    card._topicRoot = { value: 'msh' };
    card._region = { value: 'US' };
    card._gateway = { value: 'aabbccdd' };
    card._json = { checked: true };
    card._previewMt = { style: {}, textContent: '' };
    card._previewMc = { style: {}, textContent: '' };
    card._previewJson = { style: {}, textContent: '' };
    return card;
}

test('MQTT topic examples track the selected LongTurbo channel', () => {
    const card = previewCard('LongTurbo\nMeshCore');
    card._renderPreviews();
    assert.equal(card._previewMt.textContent, 'msh/US/2/e/LongTurbo/!aabbccdd');
    assert.equal(card._previewJson.textContent, 'msh/US/2/json/LongTurbo/!aabbccdd');
    assert.equal(card._previewMc.textContent, 'msh/US/2/c/MeshCore/!aabbccdd');

    card._channels.value = 'LongFast\nLongTurbo\nMeshCore';
    card._renderPreviews();
    assert.equal(
        card._previewMt.textContent,
        'msh/US/2/e/LongFast/!aabbccdd\nmsh/US/2/e/LongTurbo/!aabbccdd',
    );

    card._channels.value = 'MeshCore';
    card._renderPreviews();
    assert.equal(card._previewMt.style.display, 'none');
    assert.equal(card._previewJson.style.display, 'none');
    assert.equal(card._previewMc.style.display, '');
});

test('MQTT preview uses exact per-channel prefixes and global fallback', () => {
    const card = previewCard('LongFast\nFamily\nsnd575\nMeshCore\nDisabled');
    card._region.value = 'UA_433';
    card._channelPolicies = [
        {name: 'LongFast', index: 0, mqtt: {uplink_enabled: true, topic_prefix: ''}},
        {name: 'Family', index: 1, mqtt: {uplink_enabled: true, topic_prefix: 'msh/EU_868/LT'}},
        {name: 'snd575', index: 2, mqtt: {uplink_enabled: true, topic_prefix: 'msh/EU_868/LT'}},
        {name: 'Disabled', index: 3, mqtt: {uplink_enabled: false, topic_prefix: 'msh/other'}},
    ];
    card._renderPreviews();
    assert.deepEqual(card._previewMt.textContent.split('\n').sort(), [
        'msh/UA_433/2/e/LongFast/!aabbccdd',
        'msh/EU_868/LT/2/e/Family/!aabbccdd',
        'msh/EU_868/LT/2/e/snd575/!aabbccdd',
    ].sort());
    assert.equal(card._previewMc.textContent, 'msh/UA_433/2/c/MeshCore/!aabbccdd');
    assert.equal(card._previewJson.textContent, 'msh/UA_433/2/json/LongFast/!aabbccdd');

    // Changing the global region only changes inherited prefixes.
    card._region.value = 'UA_868';
    card._renderPreviews();
    assert.match(card._previewMt.textContent, /msh\/UA_868\/2\/e\/LongFast/);
    assert.match(card._previewMt.textContent, /msh\/EU_868\/LT\/2\/e\/Family/);

    // Primary-channel override also applies to its JSON mirror.
    card._channelPolicies[0].mqtt.topic_prefix = 'msh/UA_868/local';
    card._renderPreviews();
    assert.equal(card._previewJson.textContent, 'msh/UA_868/local/2/json/LongFast/!aabbccdd');
});

test('MQTT global preview avoids duplicate region and extra slashes', () => {
    const card = previewCard('LongFast\nMeshCore');
    card._topicRoot.value = '/msh/EU_868/';
    card._region.value = '/EU_868/';
    card._renderPreviews();
    assert.equal(card._previewMt.textContent, 'msh/EU_868/2/e/LongFast/!aabbccdd');
    assert.equal(card._previewMc.textContent, 'msh/EU_868/2/c/MeshCore/!aabbccdd');
});
