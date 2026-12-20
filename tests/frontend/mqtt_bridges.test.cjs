const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../frontend/js/configuration/mqtt_card.js'), 'utf8');

test('bridge save sends arbitrary independent settings and keeps untouched password', async () => {
    const requests = [];
    const context = {window: {}, fetch: async (url, init) => {
        requests.push([url, JSON.parse(init.body)]);
        return {ok: true, json: async () => ({installed: true, running: true, bridges: {}, mode: true})};
    }};
    vm.runInNewContext(source, context);
    const card = new context.window.MqttConfigCard({});
    const makeBox = (role, password, clear) => {
        const fields = {
            name: {value: role === 'ukraine' ? 'Community' : 'Other'}, enabled: {checked: true}, tls: {checked: true}, clear: {checked: clear},
            host: {value: role + '.example.org'}, username: {value: 'mesh'},
            local_prefix: {value: 'msh/EU_868/2/e/LongFast/'},
            remote_prefix: {value: 'msh/UA_868/2/e/LongFast/'},
            port: {value: '8883'}, password: {value: password},
        };
        return {dataset: {bridgeRole: role}, querySelector: selector =>
            fields[selector.match(/"([^"]+)"/)[1]]};
    };
    const save = {disabled: false, checked: true};
    card._bridgeLoaded = true;
    card._bridgeForm = {
        querySelectorAll: () => [makeBox('global', '', false), makeBox('ukraine', '', true), makeBox('custom-abcdef123456', '', false)],
        querySelector: () => save,
    };
    card._bridgeStatus = () => {};
    card._bridgeRender = () => {};
    await card._saveBridges();
    assert.equal(requests.length, 1);
    assert.equal(requests[0][0], '/api/config/mqtt/bridges');
    assert.equal(requests[0][1].mode, true);
    assert.equal(requests[0][1].custom.global, undefined);
    assert.equal(requests[0][1].custom.ukraine.name, 'Community');
    assert.equal(requests[0][1].custom['custom-abcdef123456'].name, 'Other');
    assert.equal(requests[0][1].custom.ukraine.password, '');
    assert.equal(requests[0][1].custom.ukraine.port, 8883);
    assert.notEqual(requests[0][1].custom['custom-abcdef123456'].host, requests[0][1].custom.ukraine.host);
});


test('custom cards have editable name and Remove, Global stays fixed', () => {
    const context = {window: {}};
    vm.runInNewContext(source, context);
    const card = new context.window.MqttConfigCard({});
    assert.match(card._bridgeFields('global'), /Global broker/);
    assert.doesNotMatch(card._bridgeFields('global'), /data-bridge-remove/);
    assert.doesNotMatch(card._bridgeFields('global'), /data-bridge="password"/);
    assert.match(card._bridgeFields('custom-abcdef123456'), /data-bridge="name"/);
    assert.match(card._bridgeFields('custom-abcdef123456'), /data-bridge-remove/);
    assert.doesNotMatch(card._bridgeFields('ukraine'), /Ukraine broker/);
});

test('adding a broker creates a disabled draft with a stable unique identifier', () => {
    const context = {window: {}, crypto: {getRandomValues: array => {
        array.fill(0xab);
        return array;
    }}};
    vm.runInNewContext(source, context);
    const card = new context.window.MqttConfigCard({});
    card._bridgeLoaded = true;
    const fields = {name: {focus() {}}, port: {}, tls: {}};
    const state = {};
    const btn = {};
    let added = false;
    const box = {querySelector: selector => selector === '[data-bridge-state]' ? state :
        fields[selector.match(/"([^"]+)"/)[1]]};
    const container = {insertAdjacentHTML: (position, html) => {
        assert.equal(position, 'beforeend');
        assert.match(html, /custom-abababababab/);
        added = true;
    }};
    card._bridgeForm = {
        querySelectorAll: () => added ? [{}, box] : [{}],
        querySelector: selector => {
            if (selector === '[data-bridge-custom]') return container;
            if (selector.startsWith('[data-bridge-role=')) return added ? box : null;
            return btn;
        }
    };
    card._bridgeStatus = () => {};
    card._addBridge();
    assert.equal(fields.port.value, '8883');
    assert.equal(fields.tls.checked, true);
    assert.equal(state.textContent, 'Not applied');
    assert.equal(added, true);
});

