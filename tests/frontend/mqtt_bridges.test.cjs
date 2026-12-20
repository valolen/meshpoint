const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../frontend/js/configuration/mqtt_card.js'), 'utf8');

test('bridge save sends two independent settings and keeps untouched password', async () => {
    const requests = [];
    const context = {window: {}, fetch: async (url, init) => {
        requests.push([url, JSON.parse(init.body)]);
        return {ok: true, json: async () => ({installed: true, running: true, bridges: {}})};
    }};
    vm.runInNewContext(source, context);
    const card = new context.window.MqttConfigCard({});
    const makeBox = (role, password, clear) => {
        const fields = {
            enabled: {checked: true}, tls: {checked: true}, clear: {checked: clear},
            host: {value: role + '.example.org'}, username: {value: 'mesh'},
            local_prefix: {value: 'msh/EU_868/2/e/LongFast/'},
            remote_prefix: {value: 'msh/UA_868/2/e/LongFast/'},
            port: {value: '8883'}, password: {value: password},
        };
        return {dataset: {bridgeRole: role}, querySelector: selector =>
            fields[selector.match(/"([^"]+)"/)[1]]};
    };
    const save = {disabled: false};
    card._bridgeLoaded = true;
    card._bridgeForm = {
        querySelectorAll: () => [makeBox('global', '', false), makeBox('ukraine', '', true)],
        querySelector: () => save,
    };
    card._bridgeStatus = () => {};
    card._bridgeRender = () => {};
    await card._saveBridges();
    assert.equal(requests.length, 1);
    assert.equal(requests[0][0], '/api/config/mqtt/bridges');
    assert.equal(requests[0][1].global.password, null);
    assert.equal(requests[0][1].ukraine.password, '');
    assert.equal(requests[0][1].ukraine.port, 8883);
    assert.notEqual(requests[0][1].global.host, requests[0][1].ukraine.host);
});
