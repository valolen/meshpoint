/**
 * Configuration → MQTT card.
 *
 * Full ``mqtt:`` block editor per docs/MQTT-AND-MESHRADAR.md: broker
 * credentials, two-gate allowlist, JSON mirror, location precision, HA.
 */

class MqttConfigCard {
    constructor(api) {
        this._api = api;
        this._root = null;
        this._passwordDirty = false;
        this._unsubDisplayUnits = null;
        this._runtimeInterval = null;
    }

    mount(root) {
        this._root = root;
        this._root.innerHTML = `
            <article class="cfg-card">
                <header class="cfg-card__head">
                    <h3 class="cfg-card__title">MQTT</h3>
                    <p class="cfg-card__hint">
                        Community MQTT gateway (meshmap.net, Home Assistant, etc.).
                        Enable below and manage per-channel permissions under Channels. Undecrypted packets never leave the device.
                    </p>
                </header>
                <div class="mqtt-runtime mqtt-runtime--disabled" data-mqtt-runtime hidden>
                    <span class="mqtt-runtime__label">BROKER</span>
                    <span class="mqtt-runtime__state" data-mqtt-runtime-text>Loading…</span>
                </div>
                <form class="cfg-form" data-mqtt-form>
                    <label class="cfg-field cfg-field--toggle">
                        <input type="checkbox" data-mqtt-enabled>
                        <span class="cfg-field__label">MQTT enabled</span>
                    </label>
                    <fieldset class="cfg-fieldset">
                        <legend class="cfg-fieldset__legend">Broker</legend>
                        <div class="cfg-row">
                            <label class="cfg-field">
                                <span class="cfg-field__label">Host</span>
                                <input class="cfg-field__input" type="text"
                                       placeholder="mqtt.meshtastic.org" data-mqtt-host>
                            </label>
                            <label class="cfg-field cfg-field--narrow">
                                <span class="cfg-field__label">Port</span>
                                <input class="cfg-field__input" type="number"
                                       min="1" max="65535" data-mqtt-port>
                            </label>
                        </div>
                        <label class="cfg-field">
                            <span class="cfg-field__label">Username</span>
                            <input class="cfg-field__input" type="text" data-mqtt-user
                                   autocomplete="off">
                        </label>
                        <label class="cfg-field">
                            <span class="cfg-field__label">Password</span>
                            <input class="cfg-field__input" type="password" data-mqtt-pass
                                   placeholder="Leave blank to keep current"
                                   autocomplete="new-password">
                        </label>
                    </fieldset>
                    <fieldset class="cfg-fieldset">
                        <legend class="cfg-fieldset__legend">Topics</legend>
                        <label class="cfg-field">
                            <span class="cfg-field__label">Topic root</span>
                            <input class="cfg-field__input" type="text" placeholder="msh"
                                   data-mqtt-topic-root>
                            <span class="cfg-field__hint">Keep as <code>msh</code>; put
                                state or region in the segment below.</span>
                        </label>
                        <label class="cfg-field">
                            <span class="cfg-field__label">Region segment</span>
                            <input class="cfg-field__input" type="text" placeholder="US"
                                   data-mqtt-region>
                        </label>
                        <label class="cfg-field">
                            <span class="cfg-field__label">Gateway ID (optional)</span>
                            <input class="cfg-field__input" type="text"
                                   placeholder="auto-derived if blank" data-mqtt-gateway>
                        </label>
                    </fieldset>
                    <p class="cfg-field__hint">Meshtastic uplink, downlink and own position precision are configured under Channels. Public transit positions are capped at 15 bits.</p>
                    <textarea data-mqtt-channels hidden></textarea>
                    <input type="hidden" data-mqtt-loc-precision>
                    <fieldset class="cfg-fieldset">
                        <legend class="cfg-fieldset__legend">Formats</legend>
                        <label class="cfg-field cfg-field--toggle">
                            <input type="checkbox" data-mqtt-json>
                            <span class="cfg-field__label">Also publish JSON mirror
                                (<code>…/2/json/…</code>)</span>
                        </label>
                        <label class="cfg-field cfg-field--toggle">
                            <input type="checkbox" data-mqtt-ha>
                            <span class="cfg-field__label">Home Assistant auto-discovery</span>
                        </label>
                        <label class="cfg-field cfg-field--toggle">
                            <input type="checkbox" data-mqtt-tls>
                            <span class="cfg-field__label">Use TLS (mqtts)</span>
                        </label>
                    </fieldset>
                    <fieldset class="cfg-fieldset">
                        <legend class="cfg-fieldset__legend">Official map</legend>
                        <label class="cfg-field cfg-field--toggle">
                            <input type="checkbox" data-mqtt-map-report>
                            <span class="cfg-field__label">
                                Publish this Meshpoint on the official Meshtastic map
                            </span>
                        </label>
                        <p class="cfg-field__hint">
                            Opt-in: publishes the node name and approximate location
                            as a public, unencrypted MQTT MapReport. No LoRa airtime
                            is used.
                        </p>
                        <div class="cfg-row">
                            <label class="cfg-field">
                                <span class="cfg-field__label">Interval (seconds)</span>
                                <input class="cfg-field__input" type="number"
                                       min="3600" max="604800" step="60"
                                       data-mqtt-map-interval>
                            </label>
                            <label class="cfg-field">
                                <span class="cfg-field__label">Position precision</span>
                                <select class="cfg-field__input"
                                        data-mqtt-map-precision>
                                    <option value="12">12 bits (most private)</option>
                                    <option value="13">13 bits</option>
                                    <option value="14">14 bits (recommended)</option>
                                    <option value="15">15 bits (most precise)</option>
                                </select>
                            </label>
                        </div>
                    </fieldset>
                    <div class="cfg-preview" data-mqtt-previews>
                        <span class="cfg-preview__label">Topic preview</span>
                        <code class="cfg-preview__value" data-mqtt-preview-mt>--</code>
                        <code class="cfg-preview__value" data-mqtt-preview-mc>--</code>
                        <code class="cfg-preview__value" data-mqtt-preview-json style="display:none">--</code>
                    </div>
                    <div class="cfg-card__actions">
                        <button class="terminal-button terminal-button--primary" type="submit">
                            Save MQTT
                        </button>
                    </div>
                    <p class="cfg-status" data-mqtt-status aria-live="polite"></p>
                </form>
            </article>
            <article class="cfg-card">
                <header class="cfg-card__head">
                    <h3 class="cfg-card__title">MQTT bridges · Mosquitto</h3>
                    <p class="cfg-card__hint">Publish selected local MQTT topics to independent brokers.
                        Global inherits the saved MQTT settings above. Bridge mode uses local Mosquitto
                        for outbound traffic only; remote downlink is not available in this mode.
                        Only forward channels you intend to share. Changing mode requires a Meshpoint restart.</p>
                </header>
                <form class="cfg-form" data-bridge-form>
                    <p class="cfg-status" data-bridge-status aria-live="polite">Loading…</p>
                    <label class="cfg-field cfg-field--toggle">
                        <input type="checkbox" data-bridge-mode disabled>
                        <span class="cfg-field__label">Use MQTT bridges</span>
                    </label>
                    ${this._bridgeFields('global')}
                    <div class="cfg-form" data-bridge-custom></div>
                    <div class="cfg-card__actions">
                        <button class="terminal-button" type="button" data-bridge-add disabled>+ Add custom broker</button>
                    </div>
                    <div class="cfg-card__actions">
                        <button class="terminal-button" type="button" data-bridge-refresh>Refresh status</button>
                        <button class="terminal-button terminal-button--primary" type="submit" data-bridge-save disabled>Apply bridges</button>
                    </div>
                </form>
            </article>
        `;
        this._bridgeForm = this._root.querySelector('[data-bridge-form]');
        this._bridgeForm.addEventListener('submit', e => {
            e.preventDefault();
            this._saveBridges();
        });
        this._bridgeForm.querySelector('[data-bridge-refresh]').addEventListener('click', () => this._loadBridges(false));
        this._bridgeForm.querySelector('[data-bridge-add]').addEventListener('click', () => this._addBridge());
        this._bridgeForm.addEventListener('click', e => {
            const remove = e.target.closest('[data-bridge-remove]');
            if (remove && !this._bridgeBusy) {
                const box = remove.closest('[data-bridge-role]');
                if (box && box.dataset.bridgeRole !== 'global') {
                    box.remove();
                    this._syncBridgeButtons();
                    this._bridgeStatus('pending', 'Broker removed from form. Apply bridges to save.');
                }
            }
        });
        this._loadBridges(true);
        this._form = this._root.querySelector('[data-mqtt-form]');
        this._enabled = this._root.querySelector('[data-mqtt-enabled]');
        this._host = this._root.querySelector('[data-mqtt-host]');
        this._port = this._root.querySelector('[data-mqtt-port]');
        this._user = this._root.querySelector('[data-mqtt-user]');
        this._pass = this._root.querySelector('[data-mqtt-pass]');
        this._topicRoot = this._root.querySelector('[data-mqtt-topic-root]');
        this._region = this._root.querySelector('[data-mqtt-region]');
        this._gateway = this._root.querySelector('[data-mqtt-gateway]');
        this._channels = this._root.querySelector('[data-mqtt-channels]');
        this._locPrecision = this._root.querySelector('[data-mqtt-loc-precision]');
        this._json = this._root.querySelector('[data-mqtt-json]');
        this._ha = this._root.querySelector('[data-mqtt-ha]');
        this._tls = this._root.querySelector('[data-mqtt-tls]');
        this._mapReport = this._root.querySelector('[data-mqtt-map-report]');
        this._mapInterval = this._root.querySelector('[data-mqtt-map-interval]');
        this._mapPrecision = this._root.querySelector('[data-mqtt-map-precision]');
        this._previewMt = this._root.querySelector('[data-mqtt-preview-mt]');
        this._previewMc = this._root.querySelector('[data-mqtt-preview-mc]');
        this._previewJson = this._root.querySelector('[data-mqtt-preview-json]');
        this._statusEl = this._root.querySelector('[data-mqtt-status]');
        this._runtimeEl = this._root.querySelector('[data-mqtt-runtime]');
        this._runtimeText = this._root.querySelector('[data-mqtt-runtime-text]');

        this._pass.addEventListener('input', () => { this._passwordDirty = true; });
        this._json.addEventListener('change', () => this._renderPreviews());
        this._form.addEventListener('submit', (e) => this._onSubmit(e));
        ['input', 'change'].forEach((ev) => {
            this._form.addEventListener(ev, () => this._renderPreviews());
        });
        this._refreshApproximateOptionLabels();
        if (window.MeshpointDisplayUnits) {
            this._unsubDisplayUnits = window.MeshpointDisplayUnits.onChange(
                () => this._refreshApproximateOptionLabels(),
            );
        }
    }

    _bridgeFields(role) {
        if (role === 'global') return `
            <fieldset class="cfg-fieldset" data-bridge-role="global">
                <legend class="cfg-fieldset__legend">Global broker</legend>
                <div class="cfg-row">
                    <code data-bridge-global>Loading…</code>
                    <span class="cfg-field__hint" data-bridge-state>Unknown</span>
                </div>
                <p class="cfg-field__hint">Inherited from the main MQTT settings and channel policies.
                    Edit the broker and credentials above.</p>
            </fieldset>`;
        return `
            <fieldset class="cfg-fieldset" data-bridge-role="${role}">
                <legend class="cfg-fieldset__legend">${role === 'global' ? 'Global broker' : 'Custom broker'}</legend>
                ${role === 'global' ? '' : `
                    <div class="cfg-row">
                        <label class="cfg-field"><span class="cfg-field__label">Broker name</span>
                            <input class="cfg-field__input" data-bridge="name" type="text" maxlength="80" required></label>
                        <button class="terminal-button" type="button" data-bridge-remove>Remove</button>
                    </div>`}
                <div class="cfg-row">
                    <label class="cfg-field cfg-field--toggle">
                        <input type="checkbox" data-bridge="enabled"> Enabled
                    </label>
                    <span class="cfg-field__hint" data-bridge-state>Unknown</span>
                </div>
                <div class="cfg-row">
                    <label class="cfg-field"><span class="cfg-field__label">Host</span>
                        <input class="cfg-field__input" data-bridge="host" type="text"></label>
                    <label class="cfg-field cfg-field--narrow"><span class="cfg-field__label">Port</span>
                        <input class="cfg-field__input" data-bridge="port" type="number" min="1" max="65535" required></label>
                </div>
                <div class="cfg-row">
                    <label class="cfg-field"><span class="cfg-field__label">Username</span>
                        <input class="cfg-field__input" data-bridge="username" type="text" autocomplete="off"></label>
                    <label class="cfg-field"><span class="cfg-field__label">Password</span>
                        <input class="cfg-field__input" data-bridge="password" type="password" autocomplete="new-password"></label>
                </div>
                <div class="cfg-row">
                    <label class="cfg-field cfg-field--toggle">
                        <input type="checkbox" data-bridge="tls"> TLS (verify certificate)
                    </label>
                    <label class="cfg-field cfg-field--toggle">
                        <input type="checkbox" data-bridge="clear"> Clear saved password
                    </label>
                </div>
                <div class="cfg-row">
                    <label class="cfg-field"><span class="cfg-field__label">Local topic prefix</span>
                        <input class="cfg-field__input" data-bridge="local_prefix" type="text" placeholder="msh/EU_868/2/e/LongFast/"></label>
                    <label class="cfg-field"><span class="cfg-field__label">Remote topic prefix</span>
                        <input class="cfg-field__input" data-bridge="remote_prefix" type="text" placeholder="msh/EU_868/2/e/LongFast/"></label>
                </div>
                <p class="cfg-field__hint">One channel per bridge; gateway IDs are appended automatically.
                    TLS off sends credentials without transport encryption. Changing connection settings clears a saved password unless re-entered.</p>
            </fieldset>`;
    }

    _syncBridgeButtons() {
        const boxes = this._bridgeForm.querySelectorAll('[data-bridge-role]');
        const count = boxes.length;
        for (const box of boxes) box.disabled = !!this._bridgeBusy;
        this._bridgeForm.querySelector('[data-bridge-mode]').disabled = !this._bridgeLoaded || this._bridgeBusy;
        this._bridgeForm.querySelector('[data-bridge-add]').disabled =
            !this._bridgeLoaded || count >= 9 || this._bridgeBusy;
        this._bridgeForm.querySelector('[data-bridge-save]').disabled =
            !this._bridgeLoaded || !this._bridgeInstalled || this._bridgeBusy;
    }

    _addBridge() {
        if (!this._bridgeLoaded || this._bridgeBusy ||
            this._bridgeForm.querySelectorAll('[data-bridge-role]').length >= 9) return;
        let role;
        do {
            role = 'custom-' + Array.from(crypto.getRandomValues(new Uint8Array(6)),
                byte => byte.toString(16).padStart(2, '0')).join('');
        } while (this._bridgeForm.querySelector('[data-bridge-role="' + role + '"]'));
        this._bridgeForm.querySelector('[data-bridge-custom]').insertAdjacentHTML('beforeend', this._bridgeFields(role));
        const box = this._bridgeForm.querySelector('[data-bridge-role="' + role + '"]');
        const field = name => box.querySelector('[data-bridge="' + name + '"]');
        field('name').value = '';
        field('port').value = '8883';
        field('tls').checked = true;
        box.querySelector('[data-bridge-state]').textContent = 'Not applied';
        field('name').focus();
        this._syncBridgeButtons();
        this._bridgeStatus('pending', 'New broker. Apply bridges to save.');
    }

    _bridgeStatus(kind, message) {
        const el = this._bridgeForm.querySelector('[data-bridge-status]');
        el.dataset.kind = kind;
        el.textContent = message;
    }

    _bridgeRender(data, fill = true) {
        this._bridgeLoaded = true;
        this._bridgeInstalled = data.installed;
        if (fill) {
            this._bridgeForm.querySelector('[data-bridge-mode]').checked = !!data.mode;
            const roles = Object.keys(data.bridges).filter(role =>
                /^(?:ukraine|custom-[0-9a-f]{12})$/.test(role));
            this._bridgeForm.querySelector('[data-bridge-custom]').innerHTML =
                roles.map(role => this._bridgeFields(role)).join('');
        }
        this._syncBridgeButtons();
        for (const [role, row] of Object.entries(data.bridges)) {
            if (!/^(?:global|ukraine|custom-[0-9a-f]{12})$/.test(role)) continue;
            const box = this._bridgeForm.querySelector('[data-bridge-role="' + role + '"]');
            if (!box) continue;
            const field = name => box.querySelector('[data-bridge="' + name + '"]');
            box.querySelector('[data-bridge-state]').textContent = row.state;
            if (role === 'global') {
                box.querySelector('[data-bridge-global]').textContent =
                    `${row.host}:${row.port} · ${row.tls ? 'TLS' : 'TCP'} · ${(row.topics || []).length} topics`;
                continue;
            }
            if (!fill) continue;
            if (role !== 'global') field('name').value = row.name || 'Custom broker';
            for (const name of ['enabled', 'tls']) field(name).checked = !!row[name];
            for (const name of ['host', 'port', 'username', 'local_prefix', 'remote_prefix']) field(name).value = row[name];
            field('password').value = '';
            field('password').placeholder = row.password_set ? 'Leave blank to keep' : 'Broker password';
            field('clear').checked = false;
        }
        this._bridgeStatus(data.installed ? 'success' : 'error',
            !data.installed ? 'Install mosquitto and mosquitto-clients on this host first.' :
                data.legacy_mode ? 'Legacy bridge settings: apply the desired mode to migrate.' :
                data.running ? 'Local Mosquitto running.' : 'Local Mosquitto stopped.');
    }

    async _loadBridges(fill) {
        if (this._bridgeBusy) return;
        this._bridgeBusy = true;
        this._syncBridgeButtons();
        try {
            const res = await fetch('/api/config/mqtt/bridges');
            const data = await res.json();
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Bridge status unavailable.');
            this._bridgeRender(data, fill || !this._bridgeLoaded);
        } catch (e) {
            this._bridgeStatus('error', e.message || 'Bridge status unavailable.');
        } finally {
            this._bridgeBusy = false;
            this._syncBridgeButtons();
        }
    }

    async _saveBridges() {
        if (this._bridgeBusy || !this._bridgeLoaded) return;
        const payload = {mode: this._bridgeForm.querySelector('[data-bridge-mode]').checked, custom: {}};
        for (const box of this._bridgeForm.querySelectorAll('[data-bridge-role]')) {
            if (box.dataset.bridgeRole === 'global') continue;
            const field = name => box.querySelector('[data-bridge="' + name + '"]');
            const row = {name: box.dataset.bridgeRole === 'global' ? 'Global' : field('name').value.trim()};
            for (const name of ['enabled', 'tls']) row[name] = field(name).checked;
            for (const name of ['host', 'username', 'local_prefix', 'remote_prefix']) row[name] = field(name).value.trim();
            row.port = Number(field('port').value);
            row.password = field('clear').checked ? '' : field('password').value || null;
            payload.custom[box.dataset.bridgeRole] = row;
        }
        this._bridgeBusy = true;
        this._syncBridgeButtons();
        this._bridgeStatus('pending', 'Applying bridges…');
        try {
            const res = await fetch('/api/config/mqtt/bridges', {
                method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
            });
            const data = await res.json();
            if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Bridge apply failed.');
            this._bridgeRender(data);
            if (data.restart_required) {
                this._bridgeStatus('success', 'Saved. Restart Meshpoint to apply the new connection mode.');
                this._api.signalRestart('MQTT connection mode changed.');
            }
        } catch (e) {
            this._bridgeStatus('error', e.message || 'Bridge apply failed.');
        } finally {
            this._bridgeBusy = false;
            this._syncBridgeButtons();
        }
    }

    _refreshApproximateOptionLabels() {
        const Units = window.MeshpointDisplayUnits;
        if (!Units || !this._locPrecision) return;
        const opt = this._locPrecision.querySelector('option[value="approximate"]');
        if (opt) opt.textContent = Units.approximateLocationOptionLabel();
    }

    render(config) {
        const mqtt = (config && config.mqtt) || {};
        if (this._enabled) this._enabled.checked = !!mqtt.enabled;
        if (this._host) this._host.value = mqtt.broker_host || '';
        if (this._port) this._port.value = mqtt.broker_port ?? 1883;
        if (this._user) this._user.value = mqtt.username || '';
        if (this._pass) {
            this._pass.value = '';
            this._pass.placeholder = mqtt.password_set
                ? 'Leave blank to keep current password'
                : 'Broker password';
        }
        this._passwordDirty = false;
        if (this._topicRoot) this._topicRoot.value = mqtt.topic_root || 'msh';
        if (this._region) this._region.value = mqtt.region_segment || 'US';
        if (this._gateway) {
            const gid = mqtt.gateway_id || '';
            this._gateway.value = gid.startsWith('!') ? gid : gid;
        }
        this._channelPolicies = config?.channels || [];
        if (this._channels) {
            const list = mqtt.publish_channels || ['LongFast', 'MeshCore'];
            this._channels.value = list.join('\n');
        }
        if (this._locPrecision) {
            this._locPrecision.value = mqtt.location_precision || 'exact';
        }
        if (this._json) this._json.checked = !!mqtt.publish_json;
        if (this._ha) this._ha.checked = !!mqtt.homeassistant_discovery;
        if (this._tls) this._tls.checked = !!mqtt.tls_enabled;
        if (this._mapReport) {
            this._mapReport.checked = !!mqtt.map_reporting_enabled;
        }
        if (this._mapInterval) {
            this._mapInterval.value = mqtt.map_report_interval_seconds ?? 3600;
        }
        if (this._mapPrecision) {
            this._mapPrecision.value = mqtt.map_report_position_precision ?? 14;
        }
        this._renderPreviews();
        this._refreshRuntime();
        this._startRuntimePolling();
    }

    _startRuntimePolling() {
        if (this._runtimeInterval) return;
        this._runtimeInterval = setInterval(() => {
            const section = document.querySelector('[data-section="configuration/mqtt"]');
            if (section && section.classList.contains('section--active')) {
                this._refreshRuntime();
            } else {
                clearInterval(this._runtimeInterval);
                this._runtimeInterval = null;
            }
        }, 10000);
    }

    async _refreshRuntime() {
        if (!this._runtimeEl) return;
        try {
            const res = await fetch('/api/config/mqtt/runtime');
            if (!res.ok) return;
            const data = await res.json();
            this._renderRuntime(data);
        } catch (_) {
            /* non-fatal */
        }
    }

    _renderRuntime(data) {
        if (!this._runtimeEl || !this._runtimeText) return;
        this._runtimeEl.hidden = false;
        this._runtimeEl.classList.remove(
            'mqtt-runtime--offline',
            'mqtt-runtime--disabled',
        );

        if (!data.config_enabled) {
            this._runtimeEl.classList.add('mqtt-runtime--disabled');
            this._runtimeText.textContent = 'MQTT disabled in config';
            return;
        }

        if (!data.publisher_active) {
            this._runtimeEl.classList.add('mqtt-runtime--offline');
            this._runtimeText.textContent =
                'Enabled but publisher not running (restart Meshpoint after save)';
            return;
        }

        const host = data.broker_host || 'broker';
        const port = data.broker_port ?? 1883;
        const prefix = data.topic_prefix || 'msh';
        const pub = data.publish_count ?? 0;
        const disc = data.disconnect_count ?? 0;

        if (!data.connected) {
            this._runtimeEl.classList.add('mqtt-runtime--offline');
            const rc = data.last_disconnect_rc ?? data.last_connect_rc;
            const rcLabel = rc != null ? ` · rc ${rc}` : '';
            this._runtimeText.textContent =
                `${host}:${port} · disconnected${rcLabel} · ${disc} drops · ${pub} published`;
            return;
        }

        const since = data.connected_since
            ? `since ${new Date(data.connected_since).toLocaleTimeString()}`
            : 'connected';
        const lastPub = data.last_publish_at
            ? ` · last pub ${new Date(data.last_publish_at).toLocaleTimeString()}`
            : '';
        this._runtimeText.textContent =
            `${host}:${port} · ${since} · ${prefix} · ${pub} published · ${disc} drops${lastPub}`;
    }

    _renderPreviews() {
        const legacy = this._parseChannels();
        const configured = this._channelPolicies || [];
        const channels = [...legacy.filter(name => !configured.some(ch => ch.name === name)),
            ...configured.filter(ch => ch.mqtt?.uplink_enabled).map(ch => ch.name)];
        const meshtasticChannels = channels.filter(
            (name) => name.toLowerCase() !== 'meshcore',
        );
        const meshcoreAllowed = channels.some(
            (name) => name.toLowerCase() === 'meshcore',
        );
        if (this._previewMt) {
            this._previewMt.style.display = meshtasticChannels.length ? '' : 'none';
            this._previewMt.textContent = meshtasticChannels.map(
                (name) => this._exampleTopic('e', name),
            ).join('\n');
        }
        if (this._previewMc) {
            this._previewMc.style.display = meshcoreAllowed ? '' : 'none';
            this._previewMc.textContent = meshcoreAllowed
                ? this._exampleTopic('c', 'MeshCore') : '';
        }
        if (this._previewJson) {
            const show = this._json && this._json.checked
                && meshtasticChannels.length > 0;
            this._previewJson.style.display = show ? '' : 'none';
            if (show) {
                this._previewJson.textContent = meshtasticChannels.filter(name => !this._channelPolicies?.some(ch => ch.name === name && ch.index !== 0)).map(
                    (name) => this._exampleTopic('json', name),
                ).join('\n');
            } else {
                this._previewJson.textContent = '';
            }
        }
    }

    _exampleTopic(segment, channel) {
        const root = ((this._topicRoot?.value || '').trim() || 'msh').replace(/^\/+|\/+$/g, '');
        const region = ((this._region?.value || '').trim() || 'US').replace(/^\/+|\/+$/g, '');
        const rootLower = root.toLowerCase();
        const regionLower = region.toLowerCase();
        const globalPrefix = !root && !region ? 'msh/US'
            : !root ? region
            : !region || rootLower === regionLower || rootLower.endsWith(`/${regionLower}`)
                ? root : `${root}/${region}`;
        // Match the Meshtastic formatter: an exact channel prefix replaces
        // the global root/region. MeshCore always uses the global prefix.
        const channelPrefix = segment === 'c' ? '' : (
            this._channelPolicies?.find(ch => ch.name === channel)?.mqtt?.topic_prefix || ''
        ).trim();
        const prefix = channelPrefix || globalPrefix;
        const gw = (this._gateway?.value || '').trim().replace(/^!/, '') || 'xxxxxxxx';
        const gateway = gw.length === 8 ? `!${gw}` : '!xxxxxxxx';
        return `${prefix}/2/${segment}/${channel}/${gateway}`;
    }

    _parseChannels() {
        const raw = (this._channels?.value || '').split(/\r?\n/);
        const out = [];
        const seen = new Set();
        raw.forEach((line) => {
            const name = line.trim();
            if (!name) return;
            const key = name.toLowerCase();
            if (seen.has(key)) return;
            seen.add(key);
            out.push(name);
        });
        return out;
    }

    async _onSubmit(event) {
        event.preventDefault();
        const channels = this._parseChannels();

        const payload = {
            enabled: this._enabled.checked,
            broker_host: this._host.value.trim(),
            broker_port: Number(this._port.value),
            username: this._user.value.trim(),
            password_unchanged: !this._passwordDirty,
            topic_root: this._topicRoot.value.trim() || 'msh',
            region_segment: this._region.value.trim() || 'US',
            gateway_id: this._gateway.value.trim(),
            publish_channels: channels.length ? channels : ['LongFast'],
            publish_json: this._json.checked,
            location_precision: this._locPrecision.value,
            homeassistant_discovery: this._ha.checked,
            map_reporting_enabled: this._mapReport
                ? this._mapReport.checked
                : false,
            map_report_interval_seconds: Number(
                this._mapInterval?.value || 3600
            ),
            map_report_position_precision: Number(
                this._mapPrecision?.value || 14
            ),
            tls_enabled: this._tls ? this._tls.checked : false,
            tls_ca_cert: '',
        };
        if (this._passwordDirty) {
            payload.password = this._pass.value;
        }
        this._setStatus('pending', 'Saving…');
        const result = await this._api.put('/api/config/mqtt', payload);
        if (result) {
            this._setStatus('success', 'Saved.');
            this._passwordDirty = false;
            if (this._pass) this._pass.value = '';
            this._api.signalRestart('MQTT settings updated.');
            if (result.mqtt) this._renderPreviews();
            if (this._bridgeForm) this._loadBridges(false);
        } else {
            this._setStatus('error', 'Save failed.');
        }
    }

    _setStatus(kind, message) {
        if (!this._statusEl) return;
        this._statusEl.dataset.kind = kind;
        this._statusEl.textContent = message;
    }
}

window.MqttConfigCard = MqttConfigCard;



