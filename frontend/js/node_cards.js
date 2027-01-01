/**
 * Rich node card list for the dashboard side panel.
 * Renders Meshtastic-app-style cards with avatar, signal,
 * telemetry chips, role, hardware, and online status.
 */
class NodeCards {
    /** Match Meshtastic-style "recently heard" (not cloud device heartbeat at 15 min). */
    static SORT_KEYS = new Set(['last_heard', 'signal', 'hops', 'packets', 'name']);
    static FILTER_KEYS = new Set(['all', 'direct', 'relayed']);
    static SORT_STORAGE_KEY = 'meshpoint.nodeCards.sortBy';
    static FILTER_STORAGE_KEY = 'meshpoint.nodeCards.filter';

    constructor(containerId, onCardClick, actions = {}) {
        this._container = document.getElementById(containerId);
        this._onCardClick = onCardClick;
        this._actions = actions;
        this._nodes = [];
        this._localNodeId = '';
        this._localConfig = null;
        this._device = null;
        fetch('/api/config', {credentials: 'same-origin'})
            .then(r => r.ok ? r.json() : null)
            .then(d => {
                this._localConfig = d?.transmit || null;
                this._localNodeId = String(this._localConfig?.node_id_hex || '').replace(/^!/, '').toLowerCase();
                this._render();
            }).catch(() => {});
        this._searchQuery = '';
        this._sortBy = this._loadSavedSort();
        this._filter = this._loadSavedFilter();
        this._favoritesOnly = false;
        this._onlineOnly = window.MeshpointNodeCardsSort.readOnlineOnly();

        const searchEl = document.getElementById('node-search');
        if (searchEl) {
            searchEl.addEventListener('input', (e) => {
                this._searchQuery = e.target.value.toLowerCase();
                this._render();
            });
        }
        this._wireSort();
        this._wireFilter();
        this._wireFavoritesToggle();
        this._wireOnlineToggle();
        if (window.MeshpointDisplayUnits) {
            window.MeshpointDisplayUnits.onChange(() => this._render());
        }
        if (window.MeshpointNodeFavorites) {
            window.MeshpointNodeFavorites.onChange(() => this._render());
        }
        document.addEventListener('meshpoint:radioView', () => this._render());
    }

    _loadSavedSort() {
        try {
            const v = localStorage.getItem(NodeCards.SORT_STORAGE_KEY);
            return NodeCards.SORT_KEYS.has(v) ? v : 'last_heard';
        } catch (_e) {
            return 'last_heard';
        }
    }

    _loadSavedFilter() {
        return window.MeshpointNodeCardsSort
            ? window.MeshpointNodeCardsSort.readSavedFilter()
            : 'all';
    }

    _saveSort(value) {
        try { localStorage.setItem(NodeCards.SORT_STORAGE_KEY, value); }
        catch (_e) { /* private mode / quota -- best-effort */ }
    }

    _saveFilter(value) {
        try { localStorage.setItem(NodeCards.FILTER_STORAGE_KEY, value); }
        catch (_e) { /* private mode / quota -- best-effort */ }
    }

    _wireSort() {
        const select = document.getElementById('node-sort');
        if (!select) return;
        select.value = this._sortBy;
        select.addEventListener('change', (e) => {
            const next = e.target.value;
            if (!NodeCards.SORT_KEYS.has(next)) return;
            this._sortBy = next;
            this._saveSort(next);
            this._render();
        });
    }

    _wireFilter() {
        const buttons = document.querySelectorAll('[data-filter]');
        if (!buttons.length) return;
        buttons.forEach((btn) => {
            const value = btn.dataset.filter;
            btn.classList.toggle('nc-pill--active', value === this._filter);
            btn.addEventListener('click', () => {
                if (!NodeCards.FILTER_KEYS.has(value)) return;
                this._filter = value;
                this._saveFilter(value);
                buttons.forEach((b) => {
                    b.classList.toggle('nc-pill--active', b.dataset.filter === value);
                });
                this._render();
                document.dispatchEvent(new CustomEvent('meshpoint:nodeCardsFilter', {
                    detail: { filter: value },
                }));
            });
        });
    }

    _wireOnlineToggle() {
        const btn = document.getElementById('node-online-toggle');
        if (!btn) return;
        const reflect = () => {
            btn.classList.toggle('nc-pill--active', this._onlineOnly);
            btn.setAttribute('aria-pressed', String(this._onlineOnly));
            btn.title = this._onlineOnly ? 'Showing recently heard nodes (click to clear)' : 'Show nodes heard within 2 hours';
        };
        reflect();
        btn.addEventListener('click', () => {
            this._onlineOnly = !this._onlineOnly;
            window.MeshpointNodeCardsSort.setOnlineOnly(this._onlineOnly);
            reflect();
            this._render();
            document.dispatchEvent(new CustomEvent('meshpoint:nodeCardsFilter', {
                detail: { filter: this._filter, onlineOnly: this._onlineOnly },
            }));
        });
    }

    _wireFavoritesToggle() {
        const btn = document.getElementById('node-favorites-toggle');
        if (!btn) return;
        this._reflectFavoritesToggle(btn);
        btn.addEventListener('click', () => {
            this._favoritesOnly = !this._favoritesOnly;
            this._reflectFavoritesToggle(btn);
            this._render();
        });
    }

    _reflectFavoritesToggle(btn) {
        const on = this._favoritesOnly;
        btn.classList.toggle('nc-pill--active', on);
        btn.setAttribute('aria-pressed', on ? 'true' : 'false');
        btn.innerHTML = on ? '\u2605' : '\u2606';
        btn.title = on ? 'Showing favorites only (click to clear)' : 'Show only favorited nodes';
    }

    loadNodes(nodes, device) {
        this._nodes = nodes;
        if (device) this._device = device;
        if (window.MeshpointRadioViewFilter) {
            MeshpointRadioViewFilter.noteNodes(nodes);
        }
        this._render();
    }

    updateFromPacket(packet) {
        if (!packet.source_id) return;
        const sig = packet.signal || {};
        const sf = sig.spreading_factor ?? packet.spreading_factor;
        const bw = sig.bandwidth_khz ?? packet.bandwidth_khz;
        const idx = this._nodes.findIndex(n => n.node_id === packet.source_id);
        if (idx >= 0) {
            const n = this._nodes[idx];
            n.last_heard = new Date().toISOString();
            if (packet.rssi != null) n.latest_rssi = packet.rssi;
            if (packet.snr != null) n.latest_snr = packet.snr;
            if (sf != null) n.latest_spreading_factor = sf;
            if (bw != null) n.latest_bandwidth_khz = bw;
            if (packet.discovery_metadata_accepted !== false && packet.decoded_payload?.long_name) {
                n.long_name = packet.decoded_payload.long_name;
            }
            this._nodes.splice(idx, 1);
            this._nodes.unshift(n);
        } else {
            this._nodes.unshift({
                node_id: packet.source_id,
                long_name: packet.discovery_metadata_accepted === false ? null : packet.decoded_payload?.long_name || null,
                short_name: packet.discovery_metadata_accepted === false ? null : packet.decoded_payload?.short_name || null,
                protocol: packet.protocol || 'meshtastic',
                last_heard: new Date().toISOString(),
                latest_rssi: packet.rssi,
                latest_snr: packet.snr,
                latest_spreading_factor: sf,
                latest_bandwidth_khz: bw,
            });
        }
        this._render();
    }

    // Exact, protocol-scoped IDs only; never resolve a relay byte or nickname.
    _findNavigationNode(id, protocol = 'meshtastic') {
        const norm = value => String(value ?? '').replace(/^!/, '').toLowerCase();
        const key = norm(id);
        if (protocol === 'meshtastic') {
            if (!/^[0-9a-f]{8}$/.test(key) || key === 'ffffffff' || key === '00000000') return null;
            if (key === this._localNodeId) return this._localCard();
        } else if (protocol === 'meshcore') {
            if (!/^mc:[0-9a-f]+$/.test(key)) return null;
        } else return null;
        return this._nodes.find(n => (n.protocol || 'meshtastic') === protocol && norm(n.node_id) === key) || null;
    }

    _localCard() {
        if (!this._localNodeId) return null;
        const existing = this._nodes.find(n => this._isLocal(n));
        const device = this._device || {};
        const config = this._localConfig || {};
        const lat = device.latitude ?? existing?.latitude;
        const lon = device.longitude ?? existing?.longitude;
        return {
            ...existing, node_id: this._localNodeId, protocol: 'meshtastic',
            long_name: config.long_name || device.long_name || existing?.long_name,
            short_name: config.short_name || device.short_name || existing?.short_name,
            latitude: lat, longitude: lon, altitude: device.altitude ?? existing?.altitude,
            has_position: lat != null && lon != null,
        };
    }

    _render() {
        const local = this._localCard();
        let working = this._nodes.filter(n => !this._isLocal(n));
        if (this._searchQuery) {
            working = working.filter(n => {
                const name = (n.long_name || n.short_name || '').toLowerCase();
                const id = (n.node_id || '').toLowerCase();
                return name.includes(this._searchQuery) || id.includes(this._searchQuery);
            });
        }
        working = this._applyFilter(working);
        if (this._onlineOnly) {
            working = window.MeshpointNodeCardsSort.applyOnlineFilter(working, true);
        }
        working = this._applySort(working);
        if (local) working.unshift(local);

        if (working.length === 0) {
            this._container.innerHTML =
                '<div class="nc-empty">No nodes found</div>';
            return;
        }

        this._container.innerHTML = working.map(n => this._buildCard(n)).join('');

        this._container.querySelectorAll('[data-favorite-toggle]').forEach((btn) => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const card = btn.closest('.nc-card');
                const nodeId = card?.dataset?.nodeId;
                if (nodeId && window.MeshpointNodeFavorites) {
                    window.MeshpointNodeFavorites.toggle(nodeId);
                }
            });
        });

        this._container.querySelectorAll('[data-node-action]').forEach(btn => {
            btn.addEventListener('click', e => {
                e.stopPropagation();
                const node = working.find(n => n.node_id === btn.closest('.nc-card')?.dataset.nodeId);
                if (!node || btn.disabled) return;
                switch (btn.dataset.nodeAction) {
                    case 'message': this._actions.onSendMessage?.(node); break;
                    case 'map': this._actions.onViewOnMap?.(node); break;
                    case 'trace': this._runTraceroute(node.node_id); break;
                }
            });
        });
        this._container.querySelectorAll('.nc-card').forEach(el => {
            el.addEventListener('click', () => {
                const nodeId = el.dataset.nodeId;
                const node = working.find(n => n.node_id === nodeId);
                if (node && this._onCardClick) this._onCardClick(node);
            });
        });
    }

    async _runTraceroute(destination) {
        if (this._traceRunning) return;
        this._traceRunning = true;
        const dialog = document.createElement('dialog');
        dialog.style.cssText = 'position:fixed;inset:0;margin:auto;width:min(420px,90vw);height:fit-content;box-sizing:border-box;background:#151e2b;color:#e5e7eb;border:1px solid #334155;border-radius:10px;padding:22px;max-width:90vw;color-scheme:dark;box-shadow:0 12px 40px #0008';
        const status = document.createElement('p');
        status.style.cssText = 'font-size:15px;font-weight:600;margin:0 0 16px;overflow-wrap:anywhere';
        status.textContent = 'Traceroute';
        const close = document.createElement('button');
        close.textContent = 'Close';
        close.className = 'terminal-button';
        close.onclick = () => dialog.close();
        dialog.append(status, close);
        document.body.appendChild(dialog);
        dialog.showModal();
        const norm = v => String(v || '').replace(/^!/, '').toLowerCase();
        const node = this._nodes.find(n => norm(n.node_id) === norm(destination));
        const target = node?.display_name || node?.long_name || node?.short_name || '!' + norm(destination);
        try {
            status.textContent = 'Traceroute to ' + target;
            const targetId = document.createElement('span');
            targetId.style.cssText = 'display:inline;font-size:12px;font-weight:400;color:#aab8ca;margin-left:8px;white-space:nowrap';
            targetId.textContent = '!' + norm(destination);
            if (target !== targetId.textContent) status.appendChild(targetId);
            const channelLabel = document.createElement('label');
            channelLabel.textContent = 'Channel ';
            const channel = document.createElement('select');
            channelLabel.append(channel);
            const hopLabel = document.createElement('label');
            hopLabel.textContent = 'Hop limit ';
            const hops = document.createElement('select');
            for (let i = 0; i <= 7; i++) hops.add(new Option(String(i), String(i)));
            hops.value = '4';
            hopLabel.append(hops);
            const send = document.createElement('button');
            send.textContent = 'Start traceroute';
            send.className = 'terminal-button terminal-button--primary';
            for (const label of [channelLabel, hopLabel]) label.style.cssText = 'display:flex;flex-direction:column;gap:6px;color:#aab8ca;font-size:12px;flex:1;min-width:0';
            for (const select of [channel,hops]) select.style.cssText = 'width:100%;padding:8px;border:1px solid #334155;border-radius:5px;background:#0d1520;color:#e5e7eb;font:inherit';
            send.disabled = true;
            const controls = document.createElement('div');
            controls.style.cssText = 'display:flex;gap:12px;align-items:center;margin:12px 0 20px';
            controls.append(channelLabel, hopLabel);
            const actions = document.createElement('div');
            actions.style.cssText = 'display:flex;justify-content:flex-end;gap:8px';
            dialog.insertBefore(controls, close);
            dialog.append(actions);
            actions.append(close, send);
            const selection = new Promise(resolve => {
                dialog.addEventListener('close', () => resolve(false), {once:true});
                send.onclick = () => resolve(true);
            });
            const [chResponse, cfgResponse] = await Promise.all([
                fetch('/api/messages/channels'), fetch('/api/config')
            ]);
            if (!chResponse.ok) throw new Error('Channel lookup failed');
            const available = (await chResponse.json()).filter(c => c.protocol === 'meshtastic');
            for (const c of available) channel.add(new Option(c.channel + ' · ' + c.name, String(c.channel)));
            if (cfgResponse.ok) {
                const config = await cfgResponse.json();
                const limit = config.transmit?.hop_limit;
                if (Number.isInteger(limit) && limit >= 0 && limit <= 7) hops.value = String(limit);
            }
            if (!available.length) throw new Error('No Meshtastic channels available');
            if (!dialog.open) return;
            send.disabled = false;
            if (!(await selection) || !dialog.open) return;
            const params = new URLSearchParams({channel:channel.value, hop_limit:hops.value});
            controls.remove();
            send.remove();
            status.textContent = 'Sending traceroute to ' + target + '…';
            const started = Date.now();
            const tx = await fetch('/api/messages/traceroute/' + encodeURIComponent(destination) + '?' + params, {method:'POST'});
            const result = await tx.json();
            if (!tx.ok || !result.success) throw new Error(result.error || result.detail || 'TX failed');
            const requestId = parseInt(result.packet_id, 16);
            status.textContent = 'Waiting for response… (' + result.packet_id + ')';
            while (dialog.open && Date.now() - started < 60000) {
                const rx = await fetch('/api/packets/by-source/' + encodeURIComponent(norm(destination)) + '?limit=100');
                if (!rx.ok) throw new Error('Packet lookup failed');
                const packets = await rx.json();
                const match = packets.find(p => p.packet_type === 'traceroute' && p.decrypted &&
                    norm(p.source_id) === norm(destination) && norm(p.destination_id) === norm(this._localNodeId) &&
                    Number(p.decoded_payload?.request_id) === requestId && Date.parse(p.timestamp) >= started - 5000);
                if (match && dialog.open) {
                    dialog.close();
                    const names = new Map(this._nodes.map(n => [norm(n.node_id), n.display_name || n.long_name || n.short_name]));
                    new PacketDetailModal().show(match, {localNodeId:this._localNodeId, elapsedMs:Date.now()-started,
                        formatNodeId:id => names.get(norm(id)) || '!' + norm(id),
                        shortNodeId:id => this._nodes.find(n => norm(n.node_id) === norm(id))?.short_name || norm(id).slice(-4)});
                    return;
                }
                await new Promise(resolve => setTimeout(resolve, 1000));
            }
            status.textContent = 'Traceroute timed out (60 s)';
        } catch (e) {
            status.textContent = String(e.message || e);
        } finally {
            this._traceRunning = false;
            if (!dialog.open) dialog.remove();
            else dialog.addEventListener('close', () => dialog.remove(), {once:true});
        }
    }

    _isLocal(n) {
        return !!this._localNodeId && (n.protocol || 'meshtastic') === 'meshtastic' && String(n.node_id || '').replace(/^!/, '').toLowerCase() === this._localNodeId;
    }

    _applyFilter(nodes) {
        if (this._filter !== 'all') nodes = nodes.filter(n => !this._isLocal(n));
        let filtered = window.MeshpointNodeCardsSort
            ? window.MeshpointNodeCardsSort.applyFilter(nodes, this._filter)
            : nodes;
        if (window.MeshpointRadioViewFilter) {
            const key = MeshpointRadioViewFilter.current();
            filtered = filtered.filter((n) => MeshpointRadioViewFilter.matchesNode(n, key));
        }
        if (this._favoritesOnly && window.MeshpointNodeFavorites) {
            const favs = new Set(window.MeshpointNodeFavorites.list());
            return filtered.filter((n) => favs.has(n.node_id));
        }
        return filtered;
    }

    _applySort(nodes) {
        const favs = window.MeshpointNodeFavorites
            ? new Set(window.MeshpointNodeFavorites.list())
            : new Set();
        if (window.MeshpointNodeCardsSort) {
            return window.MeshpointNodeCardsSort.applySort(nodes, this._sortBy, favs)
                .sort((a, b) => Number(this._isLocal(b)) - Number(this._isLocal(a)));
        }
        return nodes.slice().sort((a, b) => Number(this._isLocal(b)) - Number(this._isLocal(a)));
    }

    _buildCard(n) {
        const name = this._esc(n.display_name || n.long_name || n.short_name || n.node_id || '--');
        const shortLabel = this._esc(n.short_name || (n.node_id || '').slice(-4)).toUpperCase();
        const avatarColor = this._hashColor(n.node_id || '');
        const proto = n.protocol || 'meshtastic';
        const protoBadge = proto === 'meshcore' ? 'MC' : 'MT';
        const heardAt = n.last_heard || n.last_seen;
        const online = this._isLocal(n) || this._isOnline(heardAt);
        const onlineDot = online
            ? '<span class="nc-online nc-online--on" title="Heard within 2 hours"></span>'
            : '<span class="nc-online nc-online--off" title="Not heard within 2 hours"></span>';
        const isFav = !!(window.MeshpointNodeFavorites && window.MeshpointNodeFavorites.has(n.node_id));
        const favClass = isFav ? ' nc-card__favorite--on' : '';
        const favTitle = isFav ? 'Remove favorite' : 'Add favorite';
        const favGlyph = isFav ? '\u2605' : '\u2606';

        const signal = this._buildSignal(n);
        const telemetry = this._buildTelemetry(n);
        const meta = this._buildMeta(n);

        return `<div class="nc-card${isFav ? ' nc-card--fav' : ''}" data-node-id="${this._esc(n.node_id)}">
            <div class="nc-card__top">
                <div class="nc-avatar" style="background:${avatarColor}">${shortLabel}</div>
                <div class="nc-card__identity">
                    <div class="nc-card__name">${onlineDot} ${name}</div>
                    <div class="nc-card__heard">${this._timeAgo(heardAt)}</div>
                </div>
                <button type="button"
                        class="nc-card__favorite${favClass}"
                        data-favorite-toggle ${window.MeshpointNodeFavorites?.canEdit() ? '' : 'disabled'}
                        aria-label="${favTitle}"
                        aria-pressed="${isFav ? 'true' : 'false'}"
                        title="${favTitle}">${favGlyph}</button>
                <span class="nc-proto nc-proto--${proto}">${protoBadge}</span>
            </div>
            ${signal}
            ${telemetry}
            ${meta}
            ${this._buildActions(n, proto)}
        </div>`;
    }

    _buildActions(n, proto) {
        const local = this._isLocal(n);
        const canTrace = proto === 'meshtastic' && !local && /^!?[0-9a-f]{8}$/i.test(n.node_id);
        const svg = path => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + path + '</svg>';
        const button = (action, label, title, icon, enabled) =>
            '<button type="button" class="nc-action" data-node-action="' + action + '" title="' + title + '" aria-label="' + title + '"' + (enabled ? '' : ' disabled') + '>' + icon + '<span>' + label + '</span></button>';
        if (local) {
            return '<div class="nc-actions nc-actions--local">' +
                button('map', 'Map', n.has_position ? 'View on map' : 'No position available', svg('<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>'), !!this._actions.onViewOnMap && !!n.has_position) + '</div>';
        }
        return '<div class="nc-actions">' +
            button('message', 'Msg', 'Send message', svg('<path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.5H4l2-4a8.5 8.5 0 1 1 15-4.5Z"/><path d="M9 11h7"/>'), !!this._actions.onSendMessage && !local) +
            button('map', 'Map', n.has_position ? 'View on map' : 'No position available', svg('<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>'), !!this._actions.onViewOnMap && !!n.has_position) +
            button('trace', 'Trace', 'Traceroute', svg('<circle cx="12" cy="5" r="3"/><circle cx="5" cy="19" r="3"/><circle cx="19" cy="19" r="3"/><path d="m10.5 8-4 8m7-8 4 8"/>'), canTrace) +
            '</div>';
    }

    _buildSignal(n) {
        if (this._isLocal(n)) return '<div class="nc-card__row"><span class="nc-chip">LOCAL</span></div>';
        const parts = [];
        const rssi = n.latest_rssi ?? n.rssi;
        const snr = n.latest_snr ?? n.snr;

        if (rssi != null) {
            const q = this._signalQuality(rssi);
            parts.push(`<span class="nc-chip nc-chip--signal nc-chip--${q.cls}">
                ${this._signalBars(rssi)} ${rssi.toFixed(0)} dBm</span>`);
            if (snr != null) {
                parts.push(`<span class="nc-chip">SNR ${snr.toFixed(1)} dB</span>`);
            }
            parts.push(`<span class="nc-chip nc-chip--quality nc-chip--${q.cls}">${q.label}</span>`);
        }

        if (n.latest_hops != null) {
            parts.push(`<span class="nc-chip">${n.latest_hops} hop${n.latest_hops !== 1 ? 's' : ''}</span>`);
        }

        return parts.length
            ? `<div class="nc-card__row">${parts.join('')}</div>`
            : '';
    }

    _buildTelemetry(n) {
        const parts = [];
        const voltage = n.latest_voltage;
        const battery = n.latest_battery;
        const temp = n.latest_temperature;
        const humidity = n.latest_humidity;
        const chUtil = n.latest_channel_util;
        const airUtil = n.latest_air_util;
        const alt = n.altitude;

        if (voltage != null) {
            parts.push(`<span class="nc-chip nc-chip--telem">&#9889; ${voltage.toFixed(2)}V</span>`);
        }
        // Credit: javastraat/meshpoint 29368c0 + 5118d16
        if (battery === 101) {
            parts.push(`<span class="nc-chip nc-chip--telem">&#128268; Powered</span>`);
        } else if (battery != null && battery > 0) {
            const bt = this._batteryTier(battery);
            parts.push(`<span class="nc-chip nc-chip--${bt.cls}">${bt.icon} ${battery}%</span>`);
        }
        if (alt != null) {
            const altLabel = window.MeshpointDisplayUnits
                ? window.MeshpointDisplayUnits.formatAltitude(alt)
                : `${Math.round(alt)} ft`;
            if (altLabel) {
                parts.push(`<span class="nc-chip nc-chip--telem">&#9650; ${altLabel}</span>`);
            }
        }
        if (temp != null) {
            const tempLabel = window.MeshpointDisplayUnits
                ? window.MeshpointDisplayUnits.formatTemperature(temp)
                : `${temp.toFixed(1)}\u00B0F`;
            if (tempLabel) {
                parts.push(`<span class="nc-chip nc-chip--telem">&#127777; ${tempLabel}</span>`);
            }
        }
        if (humidity != null) {
            parts.push(`<span class="nc-chip nc-chip--telem">&#128167; ${humidity.toFixed(0)}%</span>`);
        }
        if (chUtil != null) {
            parts.push(`<span class="nc-chip nc-chip--telem">ChUtil ${chUtil.toFixed(1)}%</span>`);
        }
        if (airUtil != null) {
            parts.push(`<span class="nc-chip nc-chip--telem">AirUtil ${airUtil.toFixed(1)}%</span>`);
        }

        return parts.length
            ? `<div class="nc-card__row">${parts.join('')}</div>`
            : '';
    }

    _buildMeta(n) {
        const parts = [];
        if (n.hardware_model) {
            parts.push(`<span class="nc-chip nc-chip--meta">${this._esc(this._hardwareName(n.hardware_model))}</span>`);
        }
        if (n.role != null) {
            parts.push(`<span class="nc-chip nc-chip--meta">${this._roleName(n.role)}</span>`);
        }
        const band = this._bandLabel(n.latest_capture_source);
        if (n.latest_capture_source === 'mqtt') {
            parts.push('<span class="nc-chip nc-chip--band" title="Latest observation from MQTT">MQTT</span>');
        }
        if (band) {
            parts.push(`<span class="nc-chip nc-chip--band">${band}</span>`);
        }
        parts.push(`<span class="nc-chip nc-chip--id">!${this._esc(n.node_id)}</span>`);

        return `<div class="nc-card__row nc-card__row--meta">${parts.join('')}</div>`;
    }

    /**
     * Band from a labelled capture_source (serial_433, meshcore_usb_868).
     * Not from frequency_mhz: serial stamps a placeholder frequency today.
     */
    _bandLabel(captureSource) {
        if (!captureSource) return null;
        if (captureSource.endsWith('_433')) return '433 MHz';
        if (captureSource.endsWith('_868')) return '868 MHz';
        return null;
    }

    _signalBars(rssi) {
        const level = rssi > -80 ? 5 : rssi > -95 ? 4 : rssi > -110 ? 3 : rssi > -125 ? 2 : 1;
        let bars = '';
        for (let i = 1; i <= 5; i++) {
            const active = i <= level ? 'active' : '';
            bars += `<span class="nc-bar nc-bar--h${i} ${active}"></span>`;
        }
        return `<span class="nc-bars">${bars}</span>`;
    }

    _signalQuality(rssi) {
        if (rssi > -80) return { label: 'Excellent', cls: 'excellent' };
        if (rssi > -95) return { label: 'Good', cls: 'good' };
        if (rssi > -110) return { label: 'Fair', cls: 'fair' };
        return { label: 'Poor', cls: 'poor' };
    }

    // Credit: javastraat/meshpoint 5118d16
    _batteryTier(pct) {
        if (pct > 50) return { icon: '\u{1F50B}', cls: 'excellent' };
        if (pct > 25) return { icon: '\u{1F50B}', cls: 'fair' };
        return { icon: '\u{1FAAB}', cls: 'poor' };
    }

    // Credit: javastraat/meshpoint 39910a0
    _hardwareName(model) {
        const num = Number(model);
        if (!isNaN(num) && typeof HW_NAMES !== 'undefined') {
            return HW_NAMES[num] || String(model);
        }
        return String(model);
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

    _heardMs(ts) {
        if (!ts) return NaN;
        const raw = String(ts).trim();
        const hasTz = /[zZ]$|[+-]\d{2}:\d{2}$/.test(raw);
        const iso = hasTz ? raw : raw.replace(' ', 'T') + 'Z';
        const ms = Date.parse(iso);
        return Number.isNaN(ms) ? NaN : ms;
    }

    _isOnline(lastHeard) {
        return window.MeshpointNodeCardsSort.isOnline(lastHeard);
    }

    _timeAgo(ts) {
        if (!ts) return '--';
        const heardMs = this._heardMs(ts);
        if (Number.isNaN(heardMs)) return '--';
        const diff = Math.floor((Date.now() - heardMs) / 1000);
        if (diff < 60) return 'Now';
        if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
        if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
        return `${Math.floor(diff / 86400)}d ago`;
    }

    _hashColor(str) {
        let hash = 0;
        for (let i = 0; i < str.length; i++) {
            hash = str.charCodeAt(i) + ((hash << 5) - hash);
        }
        const hue = Math.abs(hash) % 360;
        return `hsl(${hue}, 55%, 45%)`;
    }

    _esc(str) {
        const el = document.createElement('span');
        el.textContent = str || '';
        return el.innerHTML;
    }
}

