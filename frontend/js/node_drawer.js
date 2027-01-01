/**
 * Slide-out detail drawer for a selected node.
 * Shows identity, signal, telemetry sections, and action buttons.
 */
class NodeDrawer {
    constructor(drawerId, options = {}) {
        this._drawer = document.getElementById(drawerId);
        this._onSendMessage = options.onSendMessage || null;
        this._isLocal = options.isLocal || (() => false);
        this._onTraceroute = options.onTraceroute || null;
        this._traceOptions = options.traceOptions || (() => ({}));
        this._onViewOnMap = options.onViewOnMap || null;
        this._currentNode = null;
        this._openRequest = 0;
        this._sections = {};
        this._metricsChart = null;
        this._metricsHours = 24;

        if (window.MeshpointNodeFavorites) {
            window.MeshpointNodeFavorites.onChange(() => this._refreshFavoriteButton());
        }
    }

    async open(node) {
        const request = ++this._openRequest;
        if (this._metricsChart) {
            this._metricsChart.destroy();
            this._metricsChart = null;
        }
        this._currentNode = node;
        this._metricsHours = 24;
        this._renderSkeleton(node);
        this._drawer.classList.add('nd-drawer--open');

        const [detail, metrics] = await Promise.all([
            this._fetchDetail(node.node_id),
            this._fetchMetricsHistory(node.node_id, this._metricsHours),
        ]);

        if (request !== this._openRequest) return;
        const merged = { ...node, ...detail };
        merged._metricsHistory = metrics;
        if (metrics.telemetry && metrics.telemetry.length > 0) {
            merged._telemetryHistory = metrics.telemetry.slice().reverse();
        }
        this._currentNode = merged;
        this._renderFull(merged);
    }

    close() {
        ++this._openRequest;
        if (this._metricsChart) {
            this._metricsChart.destroy();
            this._metricsChart = null;
        }
        this._drawer.classList.remove('nd-drawer--open');
        this._currentNode = null;
    }

    isOpen() {
        return this._drawer.classList.contains('nd-drawer--open');
    }

    _renderSkeleton(node) {
        const name = this._esc(node.display_name || node.long_name || node.short_name || node.node_id);
        const shortLabel = this._esc(node.short_name || (node.node_id || '').slice(-4)).toUpperCase();
        const color = this._hashColor(node.node_id || '');
        const isFav = !!(window.MeshpointNodeFavorites && window.MeshpointNodeFavorites.has(node.node_id));
        const favClass = isFav ? ' nd-header__favorite--on' : '';
        const favTitle = isFav ? 'Remove favorite' : 'Add favorite';
        const favGlyph = isFav ? '\u2605' : '\u2606';

        this._drawer.innerHTML = `
            <div class="nd-header">
                <div class="nd-header__left">
                    <div class="nd-avatar" style="background:${color}">${shortLabel}</div>
                    <div class="nd-header__info">
                        <div class="nd-header__name">${name}</div>
                        <div class="nd-header__id">!${this._esc(node.node_id)}</div>
                    </div>
                </div>
                <button class="nd-header__favorite${favClass}"
                        data-favorite-toggle ${window.MeshpointNodeFavorites?.canEdit() ? '' : 'disabled'}
                        aria-pressed="${isFav ? 'true' : 'false'}"
                        aria-label="${favTitle}"
                        title="${favTitle}">${favGlyph}</button>
                <button class="nd-close" title="Close">&times;</button>
            </div>
            <div class="nd-body">
                <div class="nd-loading">Loading details...</div>
            </div>
        `;

        this._drawer.querySelector('.nd-close').addEventListener('click', () => this.close());
        const favBtn = this._drawer.querySelector('[data-favorite-toggle]');
        if (favBtn) {
            favBtn.addEventListener('click', () => {
                if (!this._currentNode || !window.MeshpointNodeFavorites) return;
                window.MeshpointNodeFavorites.toggle(this._currentNode.node_id);
            });
        }
    }

    _refreshFavoriteButton() {
        if (!this._currentNode) return;
        const btn = this._drawer.querySelector('[data-favorite-toggle]');
        if (!btn) return;
        const isFav = !!(window.MeshpointNodeFavorites
            && window.MeshpointNodeFavorites.has(this._currentNode.node_id));
        btn.disabled = !window.MeshpointNodeFavorites?.canEdit();
        btn.classList.toggle('nd-header__favorite--on', isFav);
        btn.setAttribute('aria-pressed', isFav ? 'true' : 'false');
        const title = isFav ? 'Remove favorite' : 'Add favorite';
        btn.setAttribute('aria-label', title);
        btn.setAttribute('title', title);
        btn.innerHTML = isFav ? '\u2605' : '\u2606';
    }

    _renderFull(n) {
        const body = this._drawer.querySelector('.nd-body');
        if (!body) return;

        body.innerHTML = '';
        if (!this._isLocal(n) || n.has_position) body.appendChild(this._buildActions(n));
        body.appendChild(this._buildMetricsChartSection(n));
        body.appendChild(this._buildInfoSection(n));
        if (!this._isLocal(n)) body.appendChild(this._buildSignalSection(n));
        if ((n.protocol || 'meshtastic') === 'meshtastic') body.appendChild(this._buildTracerouteHistory(n));
        body.appendChild(this._buildDeviceMetrics(n));
        body.appendChild(this._buildEnvironmentMetrics(n));
        body.appendChild(this._buildPositionSection(n));
    }

    _buildActions(n) {
        const div = document.createElement('div');
        div.className = 'nd-actions';
        if (!n.has_position || !(this._onTraceroute && (n.protocol || 'meshtastic') === 'meshtastic' && /^!?[0-9a-f]{8}$/i.test(n.node_id))) div.classList.add('nd-actions--no-map');
        if (!n.has_position && !(this._onTraceroute && (n.protocol || 'meshtastic') === 'meshtastic' && /^!?[0-9a-f]{8}$/i.test(n.node_id))) div.classList.add('nd-actions--single');
        const glyphs = {
            message: '<path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8z"/>',
            map: '<path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0z"/><circle cx="12" cy="10" r="2.5"/>',
            trace: '<circle cx="6" cy="18" r="2"/><circle cx="18" cy="6" r="2"/><path d="M8 18h7a4 4 0 0 0 0-8H9a4 4 0 0 1 0-8h5"/>',
            nodeinfo: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
            position: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
        };
        const setLabel = (btn, glyph, label) => {
            btn.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + glyphs[glyph] + '</svg>';
            const span = document.createElement('span');
            span.textContent = label;
            btn.appendChild(span);
        };

        if (this._isLocal(n)) {
            div.classList.add('nd-actions--single');
            if (n.has_position) {
                const mapBtn = document.createElement('button');
                mapBtn.className = 'nd-action-btn';
                setLabel(mapBtn, 'map', 'Map');
                mapBtn.title = 'View on Map';
                mapBtn.addEventListener('click', () => {
                    this._onViewOnMap?.(n);
                    this.close();
                });
                div.appendChild(mapBtn);
            }
            return div;
        }

        const msgBtn = document.createElement('button');
        msgBtn.className = 'nd-action-btn nd-action-btn--primary';
        setLabel(msgBtn, 'message', 'Message');
        msgBtn.title = 'Send Message';
        msgBtn.addEventListener('click', () => {
            if (this._onSendMessage) this._onSendMessage(n);
            this.close();
        });
        div.appendChild(msgBtn);

        if (n.has_position) {
            const mapBtn = document.createElement('button');
            mapBtn.className = 'nd-action-btn';
            setLabel(mapBtn, 'map', 'Map');
            mapBtn.title = 'View on Map';
            mapBtn.addEventListener('click', () => {
                if (this._onViewOnMap) this._onViewOnMap(n);
                this.close();
            });
            div.appendChild(mapBtn);
        }

        if (this._onTraceroute && (n.protocol || 'meshtastic') === 'meshtastic' && /^!?[0-9a-f]{8}$/i.test(n.node_id)) {
            const traceBtn = document.createElement('button');
            traceBtn.className = 'nd-action-btn';
            setLabel(traceBtn, 'trace', 'Traceroute');
            traceBtn.addEventListener('click', () => this._onTraceroute(n));
            div.appendChild(traceBtn);
        }
        if (!window.meshpointReadOnly && (n.protocol || 'meshtastic') === 'meshtastic'
                && /^!?[0-9a-f]{8}$/i.test(n.node_id)) {
            for (const [kind, label] of [['nodeinfo', 'Request NodeInfo'], ['position', 'Request Position']]) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'nd-action-btn nd-action-btn--discovery';
                setLabel(btn, kind, kind === 'nodeinfo' ? 'NodeInfo' : 'Position');
                btn.title = label;
                btn.setAttribute('aria-label', label);
                btn.addEventListener('click', () => this._runDiscovery(n, kind));
                div.appendChild(btn);
            }
        }
        return div;
    }

    async _runDiscovery(node, kind) {
        if (this._discoveryRunning || window.meshpointReadOnly || this._isLocal(node)) return;
        this._discoveryRunning = true;
        const dialog = document.createElement('dialog');
        dialog.style.cssText = 'position:fixed;inset:0;margin:auto;width:min(420px,90vw);height:fit-content;box-sizing:border-box;background:#151e2b;color:#e5e7eb;border:1px solid #334155;border-radius:10px;padding:22px;max-width:90vw;color-scheme:dark;box-shadow:0 12px 40px #0008';
        const title = document.createElement('p');
        title.style.cssText = 'font-size:15px;font-weight:600;margin:0 0 16px;overflow-wrap:anywhere';
        const id = '!' + String(node.node_id).replace(/^!/, '');
        const name = node.display_name || node.long_name || node.short_name || id;
        const label = kind === 'position' ? 'Position' : 'NodeInfo';
        title.textContent = label + ' · ' + name;
        if (id !== name) {
            const targetId = document.createElement('span');
            targetId.style.cssText = 'font-size:12px;font-weight:400;color:#aab8ca;margin-left:8px;white-space:nowrap';
            targetId.textContent = id;
            title.appendChild(targetId);
        }
        const status = document.createElement('p');
        status.setAttribute('role', 'status');
        status.style.cssText = 'font-size:13px;color:#aab8ca;overflow-wrap:anywhere;margin:8px 0 16px';
        status.textContent = 'Loading channels…';
        const close = document.createElement('button');
        close.textContent = 'Close';
        close.className = 'terminal-button';
        close.onclick = () => dialog.close();
        const send = document.createElement('button');
        send.textContent = 'Request ' + label;
        send.className = 'terminal-button terminal-button--primary';
        send.disabled = true;
        const channel = document.createElement('select');
        const hops = document.createElement('select');
        for (let i = 0; i <= 7; i++) hops.add(new Option(String(i), String(i)));
        hops.value = '4';
        const controls = document.createElement('div');
        controls.style.cssText = 'display:flex;gap:12px;align-items:center;margin:12px 0';
        for (const [caption, input] of [['Channel', channel], ['Hop limit', hops]]) {
            const field = document.createElement('label');
            field.textContent = caption;
            field.style.cssText = 'display:flex;flex-direction:column;gap:6px;color:#aab8ca;font-size:12px;flex:1;min-width:0';
            input.style.cssText = 'width:100%;padding:8px;border:1px solid #334155;border-radius:5px;background:#0d1520;color:#e5e7eb;font:inherit';
            field.append(input);
            controls.append(field);
        }
        const actions = document.createElement('div');
        actions.style.cssText = 'display:flex;justify-content:flex-end;gap:8px';
        actions.append(close, send);
        dialog.append(title, controls, status, actions);
        document.body.appendChild(dialog);
        dialog.showModal();
        try {
            const selection = new Promise(resolve => {
                dialog.addEventListener('close', () => resolve(false), {once:true});
                send.onclick = () => resolve(true);
            });
            const [chResponse, cfgResponse, txResponse] = await Promise.all([
                fetch('/api/messages/channels'), fetch('/api/config'), fetch('/api/messages/status'),
            ]);
            if (!dialog.open) return;
            if (!txResponse.ok || !(await txResponse.json()).meshtastic?.discovery_enabled) {
                throw new Error('Native RF discovery unavailable');
            }
            if (!chResponse.ok) throw new Error('Channel lookup failed');
            const available = (await chResponse.json()).filter(c =>
                c.protocol === 'meshtastic' && Number.isInteger(c.channel) && c.channel >= 0 && c.channel <= 7);
            for (const c of available) channel.add(new Option(c.channel + ' · ' + c.name, String(c.channel)));
            if (!available.length) throw new Error('No Meshtastic channels available');
            if (cfgResponse.ok) {
                const config = await cfgResponse.json();
                const limit = config.transmit?.hop_limit;
                if (Number.isInteger(limit) && limit >= 0 && limit <= 7) hops.value = String(limit);
            }
            status.textContent = '';
            send.disabled = false;
            if (!(await selection) || !dialog.open) return;
            const params = new URLSearchParams({channel:channel.value, hop_limit:hops.value});
            channel.disabled = hops.disabled = true;
            send.remove();
            status.textContent = 'Sending…';
            const response = await fetch('/api/messages/discovery/' + encodeURIComponent(node.node_id)
                + '/' + kind + '?' + params, {method:'POST', credentials:'same-origin'});
            const result = await response.json();
            if (!response.ok || !result.success) throw new Error(result.error || result.detail || 'TX failed');
            const deadline = Date.now() + 100000;
            status.textContent = 'Waiting for response… (' + result.packet_id + ')';
            while (dialog.open && Date.now() < deadline) {
                const rx = await fetch('/api/messages/discovery/status/' + encodeURIComponent(result.packet_id));
                if (!rx.ok) throw new Error('Request status unavailable');
                const exchange = await rx.json();
                if (!dialog.open) return;
                if (exchange.status === 'response_received') {
                    status.textContent = exchange.metadata_accepted === false
                        ? 'Response received · newer data retained' : 'Response received';
                    if (this._currentNode?.node_id === node.node_id) await this.open(this._currentNode).catch(() => {});
                    return;
                }
                if (exchange.status === 'transmission_failed') throw new Error(exchange.error || 'TX failed');
                if (exchange.status === 'timeout') break;
                await new Promise(resolve => setTimeout(resolve, 1000));
            }
            status.textContent = 'Timeout (90 s). The node may be limiting replies; this does not mean it is offline.';
        } catch (e) {
            status.textContent = String(e.message || e);
            send.disabled = true;
        } finally {
            this._discoveryRunning = false;
            if (!dialog.open) dialog.remove();
            else dialog.addEventListener('close', () => dialog.remove(), {once:true});
        }
    }

    _buildTracerouteHistory(n) {
        const section = document.createElement('div');
        section.className = 'nd-section';
        const header = document.createElement('div');
        header.className = 'nd-section__header';
        header.innerHTML = '<span class="nd-section__title">Traceroutes</span><span class="nd-section__arrow">▶</span>';
        const content = document.createElement('div');
        content.className = 'nd-section__content';
        content.style.display = 'none';
        const list = document.createElement('div');
        const more = document.createElement('button');
        more.className = 'nd-action-btn';
        more.textContent = 'Show more';
        more.hidden = true;
        content.append(list, more);
        let offset = 0, busy = false;
        const norm = id => String(id || '').replace(/^!/, '').toLowerCase();
        const load = async () => {
            if (busy) return;
            busy = true;
            more.disabled = true;
            const notice = document.createElement('div');
            notice.textContent = 'Loading…';
            list.appendChild(notice);
            try {
                const res = await fetch('/api/packets/traceroutes/' + encodeURIComponent(n.node_id) + '?limit=10&offset=' + offset);
                if (!res.ok) throw new Error('History unavailable');
                const packets = await res.json();
                notice.remove();
                const opts = this._traceOptions();
                const name = id => opts.formatNodeId?.(id) || '!' + norm(id);
                for (const p of packets) {
                    const response = !!p.decoded_payload?.request_id;
                    const from = response ? p.destination_id : p.source_id;
                    const to = response ? p.source_id : p.destination_id;
                    const role = norm(n.node_id) === norm(from) ? 'Origin' : norm(n.node_id) === norm(to) ? 'Target' : 'Transit';
                    const button = document.createElement('button');
                    button.className = 'nd-action-btn';
                    button.style.cssText = 'display:block;width:100%;text-align:left;margin:4px 0;padding:7px;white-space:normal';
                    const title = document.createElement('div');
                    title.textContent = name(from) + ' → ' + name(to);
                    const meta = document.createElement('small');
                    meta.textContent = new Date(p.timestamp).toLocaleString() + ' · ' + role + ' · ' + (response ? 'Reply' : 'Request');
                    button.append(title, meta);
                    button.onclick = () => new PacketDetailModal().show(p, opts);
                    list.appendChild(button);
                }
                offset += packets.length;
                if (!offset) list.textContent = 'No traceroutes recorded';
                more.hidden = packets.length < 10;
            } catch (e) {
                notice.textContent = e.message;
                more.hidden = false;
            } finally {
                busy = false;
                more.disabled = false;
            }
        };
        header.onclick = () => {
            const opening = content.style.display === 'none';
            content.style.display = opening ? '' : 'none';
            header.querySelector('.nd-section__arrow').textContent = opening ? '▼' : '▶';
            if (opening && !offset && !busy) { list.textContent = ''; load(); }
        };
        more.onclick = load;
        section.append(header, content);
        return section;
    }

    _buildInfoSection(n) {
        const rows = [];
        if (n.hardware_model) rows.push(['Hardware', this._hardwareName(n.hardware_model)]);
        if (n.role != null) rows.push(['Role', this._roleName(n.role)]);
        rows.push(['Protocol', (n.protocol || 'meshtastic').toUpperCase()]);
        const band = this._bandLabel(n.latest_capture_source);
        if (band) rows.push(['Band', band]);
        if (n.latest_capture_source === 'mqtt') {
            rows.push(['Last source', 'MQTT']);
            rows.push(['MQTT topic', n.latest_mqtt_topic || 'Not recorded']);
        }
        if (n.firmware_version) rows.push(['Firmware', n.firmware_version]);
        rows.push(['Node ID', `!${n.node_id}`]);
        rows.push(['First Seen', this._formatDate(n.first_seen)]);
        rows.push(['Last Heard', this._formatDate(n.last_heard)]);
        if (n.packet_count) rows.push(['Packets', n.packet_count.toLocaleString()]);

        return this._buildSection('Node Info', rows, true);
    }

    _buildMetricsChartSection(n) {
        const section = document.createElement('div');
        section.className = 'nd-section nd-section--chart';

        const header = document.createElement('div');
        header.className = 'nd-section__header';
        header.innerHTML = `<span class="nd-section__title">Metrics over time</span>
            <span class="nd-section__arrow">\u25BC</span>`;

        const content = document.createElement('div');
        content.className = 'nd-section__content nd-metrics';

        const range = document.createElement('div');
        range.className = 'nd-metrics__range';
        range.setAttribute('role', 'group');
        range.setAttribute('aria-label', 'Time range');
        const ranges = [
            { h: 1, label: '1H' },
            { h: 6, label: '6H' },
            { h: 24, label: '24H' },
            { h: null, label: 'All' },
        ];
        ranges.forEach(({ h, label }) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'nd-metrics__range-btn';
            btn.textContent = label;
            if (h === this._metricsHours) btn.classList.add('nd-metrics__range-btn--active');
            if (h === null && this._metricsHours === null) {
                btn.classList.add('nd-metrics__range-btn--active');
            }
            btn.addEventListener('click', () => this._onMetricsRangeChange(n.node_id, h, range));
            range.appendChild(btn);
        });
        content.appendChild(range);

        const wrap = document.createElement('div');
        wrap.className = 'nd-metrics__chart-wrap';
        const canvas = document.createElement('canvas');
        canvas.className = 'nd-metrics__canvas';
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', 'Node metrics chart');
        wrap.appendChild(canvas);
        content.appendChild(wrap);

        const hint = document.createElement('p');
        hint.className = 'nd-metrics__hint';
        hint.textContent =
            'Built from telemetry packets and per-packet RSSI. Click legend labels to show or hide lines (RSSI is off by default when there are many points).';
        content.appendChild(hint);

        const empty = document.createElement('div');
        empty.className = 'nd-metrics__empty';
        empty.style.display = 'none';
        empty.textContent = 'Not enough history yet. Values appear as telemetry packets arrive.';
        content.appendChild(empty);

        if (window.NodeMetricsChart) {
            this._metricsChart = new NodeMetricsChart(canvas);
            const ok = this._metricsChart.render(n._metricsHistory);
            if (!ok) {
                wrap.style.display = 'none';
                empty.style.display = 'block';
            }
        } else {
            wrap.style.display = 'none';
            empty.style.display = 'block';
            empty.textContent = 'Chart library not loaded.';
        }

        header.addEventListener('click', () => {
            const visible = content.style.display !== 'none';
            content.style.display = visible ? 'none' : '';
            header.querySelector('.nd-section__arrow').textContent = visible ? '\u25B6' : '\u25BC';
        });

        section.appendChild(header);
        section.appendChild(content);
        return section;
    }

    async _onMetricsRangeChange(nodeId, hours, rangeEl) {
        this._metricsHours = hours;
        rangeEl.querySelectorAll('.nd-metrics__range-btn').forEach((btn) => {
            btn.classList.remove('nd-metrics__range-btn--active');
        });
        const labels = { 1: '1H', 6: '6H', 24: '24H' };
        const activeLabel = hours == null ? 'All' : labels[hours];
        rangeEl.querySelectorAll('.nd-metrics__range-btn').forEach((btn) => {
            if (btn.textContent === activeLabel) {
                btn.classList.add('nd-metrics__range-btn--active');
            }
        });

        const request = this._openRequest;
        const metrics = await this._fetchMetricsHistory(nodeId, hours);
        if (request !== this._openRequest || this._metricsHours !== hours) return;
        if (this._currentNode) {
            this._currentNode._metricsHistory = metrics;
            this._currentNode._telemetryHistory = (metrics.telemetry || []).slice().reverse();
        }
        if (this._metricsChart) {
            const wrap = this._drawer.querySelector('.nd-metrics__chart-wrap');
            const empty = this._drawer.querySelector('.nd-metrics__empty');
            const ok = this._metricsChart.render(metrics);
            if (wrap && empty) {
                wrap.style.display = ok ? '' : 'none';
                empty.style.display = ok ? 'none' : 'block';
            }
        }
    }

    _buildSignalSection(n) {
        const rssi = n.latest_rssi ?? n.rssi;
        const snr = n.latest_snr ?? n.snr;
        const rows = [];

        if (rssi != null) {
            const q = this._signalQuality(rssi);
            rows.push(['RSSI', `${rssi.toFixed(1)} dBm`]);
            rows.push(['Quality', q.label]);
        }
        if (snr != null) rows.push(['SNR', `${snr.toFixed(1)} dB`]);
        if (n.latest_hops != null) rows.push(['Hops', n.latest_hops]);

        return this._buildSection('Signal', rows, true);
    }

    _buildDeviceMetrics(n) {
        const rows = [];
        const v = n.latest_voltage;
        const b = n.latest_battery;
        const ch = n.latest_channel_util;
        const air = n.latest_air_util;

        if (v != null) rows.push(['Voltage', `${v.toFixed(2)} V`]);
        // Credit: javastraat/meshpoint 29368c0
        if (b === 101) {
            rows.push(['Battery', '\u{1F50C} Powered']);
        } else if (b != null && b > 0) {
            rows.push(['Battery', `${b}%`]);
        }
        if (ch != null) rows.push(['Channel Util', `${ch.toFixed(1)}%`]);
        if (air != null) rows.push(['Air Util TX', `${air.toFixed(1)}%`]);

        const telem = n._telemetryHistory;
        if (telem && telem.length > 0) {
            const latest = telem[0];
            if (latest.uptime_seconds) {
                rows.push(['Uptime', this._formatUptime(latest.uptime_seconds)]);
            }
        }

        return this._buildSection('Device Metrics', rows, rows.length > 0);
    }

    _buildEnvironmentMetrics(n) {
        const rows = [];
        const temp = n.latest_temperature;
        const hum = n.latest_humidity;

        if (temp != null) {
            const tempLabel = window.MeshpointDisplayUnits
                ? window.MeshpointDisplayUnits.formatTemperature(temp)
                : `${temp.toFixed(1)}\u00B0F`;
            if (tempLabel) rows.push(['Temperature', tempLabel]);
        }
        if (hum != null) rows.push(['Humidity', `${hum.toFixed(0)}%`]);

        if (temp != null && hum != null) {
            const dpC = this._dewPointCelsius(temp, hum);
            const dpLabel = window.MeshpointDisplayUnits
                ? window.MeshpointDisplayUnits.formatTemperature(dpC)
                : `${(dpC * 9 / 5 + 32).toFixed(1)}\u00B0F`;
            if (dpLabel) rows.push(['Dew Point', dpLabel]);
        }

        const telem = n._telemetryHistory;
        if (telem && telem.length > 0) {
            const latest = telem[0];
            if (latest.barometric_pressure) {
                rows.push(['Pressure', `${latest.barometric_pressure.toFixed(1)} hPa`]);
            }
        }

        return this._buildSection('Environment', rows, rows.length > 0);
    }

    _buildPositionSection(n) {
        const rows = [];
        if (n.latitude != null) rows.push(['Latitude', n.latitude.toFixed(6)]);
        if (n.longitude != null) rows.push(['Longitude', n.longitude.toFixed(6)]);
        if (n.altitude != null) {
            const altLabel = window.MeshpointDisplayUnits
                ? window.MeshpointDisplayUnits.formatAltitude(n.altitude)
                : `${Math.round(n.altitude)} ft`;
            if (altLabel) rows.push(['Altitude', altLabel]);
        }

        return this._buildSection('Position', rows, rows.length > 0);
    }

    _buildSection(title, rows, expanded) {
        const section = document.createElement('div');
        section.className = 'nd-section';

        const header = document.createElement('div');
        header.className = 'nd-section__header';
        header.innerHTML = `<span class="nd-section__title">${title}</span>
            <span class="nd-section__arrow">${expanded ? '\u25BC' : '\u25B6'}</span>`;

        const content = document.createElement('div');
        content.className = 'nd-section__content';
        if (!expanded || rows.length === 0) content.style.display = 'none';

        if (rows.length === 0) {
            content.innerHTML = '<div class="nd-section__empty">No data available</div>';
        } else {
            rows.forEach(([label, value]) => {
                const row = document.createElement('div');
                row.className = label === 'MQTT topic' ? 'nd-row nd-row--topic' : 'nd-row';
                row.innerHTML = `<span class="nd-row__label">${label}</span>
                    <span class="nd-row__value">${this._esc(String(value))}</span>`;
                content.appendChild(row);
            });
        }

        header.addEventListener('click', () => {
            const visible = content.style.display !== 'none';
            content.style.display = visible ? 'none' : '';
            header.querySelector('.nd-section__arrow').textContent = visible ? '\u25B6' : '\u25BC';
        });

        section.appendChild(header);
        section.appendChild(content);
        return section;
    }

    async _fetchDetail(nodeId) {
        try {
            const res = await fetch(`/api/nodes/${nodeId}`);
            if (!res.ok) return {};
            return await res.json();
        } catch { return {}; }
    }

    async _fetchMetricsHistory(nodeId, hours) {
        try {
            let url = `/api/nodes/${encodeURIComponent(nodeId)}/metrics_history?limit=500`;
            if (hours != null) url += `&hours=${hours}`;
            const res = await fetch(url);
            if (!res.ok) return { telemetry: [], signal: [] };
            return await res.json();
        } catch {
            return { telemetry: [], signal: [] };
        }
    }

    _signalQuality(rssi) {
        if (rssi > -80) return { label: 'Excellent', cls: 'excellent' };
        if (rssi > -95) return { label: 'Good', cls: 'good' };
        if (rssi > -110) return { label: 'Fair', cls: 'fair' };
        return { label: 'Poor', cls: 'poor' };
    }

    _roleName(role) {
        const names = {
            0: 'CLIENT', 1: 'CLIENT_MUTE', 2: 'ROUTER',
            3: 'ROUTER_CLIENT', 4: 'REPEATER', 5: 'TRACKER',
            6: 'SENSOR', 7: 'TAK', 8: 'CLIENT_HIDDEN',
            9: 'LOST_AND_FOUND', 10: 'TAK_TRACKER',
        };
        if (typeof role === 'number') return names[role] || `ROLE_${role}`;
        return String(role).toUpperCase();
    }

    // Credit: javastraat/meshpoint 39910a0
    _hardwareName(model) {
        const num = Number(model);
        if (!isNaN(num) && typeof HW_NAMES !== 'undefined') {
            return HW_NAMES[num] || String(model);
        }
        return String(model);
    }

    /** Band from labelled capture_source (serial_433, meshcore_usb_868). */
    _bandLabel(captureSource) {
        if (!captureSource) return null;
        if (captureSource.endsWith('_433')) return '433 MHz';
        if (captureSource.endsWith('_868')) return '868 MHz';
        return null;
    }

    /** @param {number} tempC stored Meshtastic environment temperature (Celsius). */
    _dewPointCelsius(tempC, humidity) {
        const a = 17.27;
        const b = 237.7;
        const alpha = (a * tempC) / (b + tempC) + Math.log(humidity / 100);
        return (b * alpha) / (a - alpha);
    }

    _formatDate(ts) {
        if (!ts) return '--';
        const d = new Date(ts);
        return d.toLocaleString([], {
            month: 'short', day: 'numeric',
            hour: '2-digit', minute: '2-digit',
        });
    }

    _formatUptime(seconds) {
        const d = Math.floor(seconds / 86400);
        const h = Math.floor((seconds % 86400) / 3600);
        const m = Math.floor((seconds % 3600) / 60);
        if (d > 0) return `${d}d ${h}h`;
        if (h > 0) return `${h}h ${m}m`;
        return `${m}m`;
    }

    _hashColor(str) {
        let hash = 0;
        for (let i = 0; i < str.length; i++) {
            hash = str.charCodeAt(i) + ((hash << 5) - hash);
        }
        return `hsl(${Math.abs(hash) % 360}, 55%, 45%)`;
    }

    _esc(str) {
        const el = document.createElement('span');
        el.textContent = str || '';
        return el.innerHTML;
    }
}

