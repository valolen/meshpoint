/**
 * Simple live packet feed for the local Meshpoint dashboard.
 * Renders incoming packets via WebSocket; row click opens PacketDetailModal.
 */
class SimplePacketFeed {
    constructor(tbodyId, maxRows) {
        this._tbody = document.getElementById(tbodyId);
        this._maxRows = maxRows || 200;
        this._count = 0;
        this._packets = [];
        this._seenLoRaWAN = new Set();
        this._transport = 'all';
        this._nodeByLastByte = new Map();
        this._nodeById = new Map();
        this._onFocus = null;
        this._nodes = [];
        this._filterResetters = [];
        this._sourceIds = new Set();
        this._sourceMode = 'both';
        this._installSourceFilter();
        this._columnFilters = new Map();
        this._installColumnFilters();
        const pills = document.getElementById('packet-preset-pills');
        if (window.MeshpointRadioViewFilter) {
            MeshpointRadioViewFilter.wirePills(pills);
            document.addEventListener(MeshpointRadioViewFilter.EVENT, () => this._render());
        }
        this._installTransport(pills);
        this._installClearAll(pills);
    }

    isMqtt(packet) {
        return packet.capture_source === 'mqtt' || packet.capture_source === 'mqtt_local';
    }

    _isRF(packet) {
        if (this.isMqtt(packet)) return false;
        const source = String(packet.capture_source || '');
        return packet.protocol === 'lorawan' || source === 'concentrator' ||
            source.startsWith('meshcore_usb') || source.startsWith('meshtastic_usb') ||
            (packet.signal?.rssi ?? packet.rssi) < 0;
    }

    _matchesTransport(packet) {
        return this._transport === 'mqtt' ? this.isMqtt(packet) :
            this._transport === 'rf' ? this._isRF(packet) : true;
    }

    _installTransport(pills) {
        if (!pills) return;
        const group = document.createElement('span');
        group.style.cssText = 'display:inline-flex;gap:4px;align-items:center;border-left:1px solid #344154;padding-left:8px;margin-left:8px';
        group.setAttribute('role','group');
        group.setAttribute('aria-label','Packet transport');
        const buttons = ['rf','mqtt'].map(key => {
            const btn = document.createElement('button');
            btn.type = 'button'; btn.className = 'nc-pill'; btn.textContent = key.toUpperCase();
            btn.addEventListener('click', () => {
                this._transport = this._transport === key ? 'all' : key;
                this._reflectTransport(); this._render();
            });
            group.appendChild(btn); return [key,btn];
        });
        this._reflectTransport = () => buttons.forEach(([key,btn]) => {
            btn.classList.toggle('nc-pill--active', this._transport === key);
            btn.setAttribute('aria-pressed', String(this._transport === key));
        });
        this._reflectTransport();
        pills.after(group);
        this._transportGroup = group;
    }

    _installClearAll(pills) {
        if (!pills) return;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'nc-pill';
        btn.textContent = 'Clear all filters';
        btn.style.marginLeft = '8px';
        btn.addEventListener('click', () => {
            this._sourceIds.clear();
            this._sourceMode = 'both';
            this._columnFilters.clear();
            this._transport = 'all';
            this._reflectTransport?.();
            for (const reset of this._filterResetters) reset();
            if (window.MeshpointRadioViewFilter) MeshpointRadioViewFilter.set('all');
            else this._render();
        });
        (this._transportGroup || pills).after(btn);
    }

    setOnFocus(cb) {
        this._onFocus = cb;
    }

    loadNodes(nodes) {
        this._nodes = nodes;
        this._nodeByLastByte.clear();
        this._nodeById.clear();
        for (const node of nodes) {
            const id = this._normalizeId(node.node_id);
            const protocol = node.protocol || 'meshtastic';
            if (!id) continue;
            this._nodeById.set(protocol + ':' + id, node);
            if (protocol === 'meshtastic' && /^[0-9a-f]{8}$/.test(id)) {
                const key = id.slice(-2);
                const candidates = this._nodeByLastByte.get(key) || new Set();
                candidates.add(id);
                this._nodeByLastByte.set(key, candidates);
            }
        }
        this._render();
    }

    addLoRaWANFrame(frame) {
        if (!frame || !Number.isSafeInteger(frame.id) || frame.id < 1) return;
        if (this._seenLoRaWAN.has(frame.id)) return;
        this._seenLoRaWAN.add(frame.id);
        if (this._seenLoRaWAN.size > 2000) this._seenLoRaWAN.delete(this._seenLoRaWAN.values().next().value);
        const header = frame.header || {};
        const address = header.dev_eui ? 'lw:DevEUI:' + header.dev_eui : header.dev_addr ? 'lw:DevAddr:' + header.dev_addr : null;
        const down = String(frame.frame_type).endsWith('_down');
        this.addPacket({ ...frame, protocol: 'lorawan', packet_type: frame.frame_type || 'unknown',
            packet_id: 'lw:' + frame.id, source_id: down ? null : address,
            destination_id: down ? address : null, capture_source: 'concentrator',
            decoded_payload: header, decrypted: false });
    }

    _packetTime(p) {
        const value = p.rx_time ? Number(p.rx_time) * 1000 : Date.parse(p.timestamp || '');
        return Number.isFinite(value) ? value : 0;
    }

    addPacket(packet) {
        if (this.isMqtt(packet) && packet.packet_id && packet.source_id) {
            const idx = this._packets.findIndex(p => this.isMqtt(p) &&
                p.protocol === packet.protocol && p.packet_id === packet.packet_id &&
                p.source_id === packet.source_id);
            if (idx >= 0) {
                const prior = this._packets[idx];
                this._packets[idx] = {...prior, ...packet,
                    mqtt_topic: packet.mqtt_topic || prior.mqtt_topic,
                    mqtt_gateway_id: packet.mqtt_gateway_id || prior.mqtt_gateway_id,
                    mqtt_channel: packet.mqtt_channel || prior.mqtt_channel};
                this._render(); return;
            }
        }
        this._packets.unshift(packet);
        // History snapshots and live events can overlap or arrive out of order.
        this._packets.sort((a, b) => this._packetTime(b) - this._packetTime(a));
        if (this._packets.length > this._maxRows) {
            this._packets.length = this._maxRows;
        }
        this._count += 1;
        if (window.MeshpointRadioViewFilter) {
            MeshpointRadioViewFilter.notePacket(packet);
        }
        this._render();
    }

    _render() {
        if (!this._tbody) return;
        const key = window.MeshpointRadioViewFilter
            ? MeshpointRadioViewFilter.current()
            : 'all';
        const radioVisible = window.MeshpointRadioViewFilter
            ? this._packets.filter((p) => MeshpointRadioViewFilter.matchesPacket(p, key))
            : this._packets;
        const visible = radioVisible.filter(p => this._matchesTransport(p) && this._matchesSource(p) && this._matchesColumns(p));
        this._tbody.replaceChildren();
        for (const packet of visible) {
            this._tbody.appendChild(this._buildRow(packet));
        }
        const countEl = document.getElementById('packet-count');
        if (countEl) countEl.textContent = (key !== 'all' || this._transport !== 'all' || this._sourceIds.size || this._columnFilters.size) ? `${visible.length}/${this._packets.length}` : this._count;
    }



    _columnValue(p, key) {
        const sig = p.signal || {};
        switch(key) {
            case 'time': return this._formatTime(p);
            case 'protocol': return p.protocol || 'meshtastic';
            case 'dest': return this._shortId(p.destination_id);
            case 'type': return p.packet_type || '--';
            case 'rssi': return this._displayRssi(sig.rssi ?? p.rssi);
            case 'snr': return sig.snr ?? p.snr;
            case 'preset': return window.ModemPresetLabel ? ModemPresetLabel.fromPacket(p)?.chip || '--' : '--';
            case 'freq': return sig.frequency_mhz ?? p.frequency_mhz;
            case 'sf': return sig.spreading_factor ?? p.spreading_factor;
            case 'hops': {
                const n = p.protocol === 'meshcore' ? p.decoded_payload?.meshcore_hops :
                    p.hop_start > 0 ? p.hop_start-p.hop_limit : null;
                return n == null ? 'Unknown' : n === 0 ? 'Direct' : 'Relayed';
            }
            case 'details': return this._summarize(p);
        }
    }

    _matchesColumns(p) {
        for (const [key, f] of this._columnFilters) {
            const v = this._columnValue(p,key);
            if (f.kind === 'set' && !f.values.has(String(v ?? '--'))) return false;
            if (f.kind === 'text' && !String(v ?? '').toLowerCase().includes(f.value)) return false;
            if (f.kind === 'range' && (v == null || !Number.isFinite(Number(v)) ||
                (f.min !== '' && Number(v)<Number(f.min)) ||
                (f.max !== '' && Number(v)>Number(f.max)))) return false;
        }
        return true;
    }

    _installColumnFilters() {
        const headers = this._tbody?.closest('table')?.querySelectorAll('thead th') || [];
        for (const th of headers) {
            const title = th.textContent.trim();
            const key = title.toLowerCase();
            if (!['time','protocol','dest','type','rssi','snr','preset','freq','sf','hops','details'].includes(key)) continue;
            const kind = ['rssi','snr'].includes(key) ? 'range' : ['time','details'].includes(key) ? 'text' : 'set';
            const btn = document.createElement('button');
            btn.type='button';
            btn.textContent=title+' ▾';
            btn.style.cssText='background:none;border:0;color:inherit;font:inherit;cursor:pointer;padding:0';
            btn.setAttribute('aria-expanded','false');
            th.replaceChildren(btn);
            const panel=document.createElement('div');
            panel.hidden=true;
            panel.style.cssText='position:fixed;z-index:10000;width:min(250px,90vw);padding:10px;background:#172033;color:#e2e8f0;border:1px solid #475569;border-radius:6px;box-shadow:0 6px 20px #0006;font:13px sans-serif;text-align:left';
            document.body.append(panel);
            const apply=f=>{
                if(f) this._columnFilters.set(key,f); else this._columnFilters.delete(key);
                btn.style.color=f?'#22d3ee':'inherit';
                this._render();
            };
            const close=()=>{panel.hidden=true;btn.setAttribute('aria-expanded','false');};
            const build=()=>{
                panel.replaceChildren();
                const current=this._columnFilters.get(key);
                if(kind==='range'){
                    const inputs=['min','max'].map(k=>{
                        const el=document.createElement('input');
                        el.type='number';el.step='any';el.placeholder=k==='min'?'Minimum':'Maximum';
                        el.value=current?.[k]??'';
                        el.style.cssText='width:100%;box-sizing:border-box;margin-bottom:6px';
                        panel.append(el);return el;
                    });
                    const update=()=>{const [min,max]=inputs.map(el=>el.value);apply(min===''&&max===''?null:{kind,min,max});};
                    inputs.forEach(el=>el.addEventListener('input',update));
                }else if(kind==='text'){
                    const el=document.createElement('input');el.type='search';el.placeholder='Contains...';el.value=current?.value||'';
                    el.style.cssText='width:100%;box-sizing:border-box;margin-bottom:6px';
                    el.addEventListener('input',()=>apply(el.value?{kind,value:el.value.toLowerCase()}:null));panel.append(el);
                }else{
                    const values=new Set(this._packets.map(p=>String(this._columnValue(p,key)??'--')));
                    if(key==='hops') ['Direct','Relayed','Unknown'].forEach(v=>values.add(v));
                    if(key==='type') ['text','position','telemetry','nodeinfo','routing','admin','traceroute','neighborinfo','waypoint','range_test','store_forward','detection_sensor','paxcounter','map_report','encrypted','unknown'].forEach(v=>values.add(v));
                    if(current) current.values.forEach(v=>values.add(v));
                    const list=document.createElement('div');list.style.cssText='max-height:240px;overflow:auto';
                    const selected=new Set(current?.values || []);
                    for(const v of [...values].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}))){
                        const label=document.createElement('label');label.style.cssText='display:flex;gap:6px;padding:4px;cursor:pointer';
                        const cb=document.createElement('input');cb.type='checkbox';cb.checked=selected.has(v);
                        cb.addEventListener('change',()=>{if(cb.checked)selected.add(v);else selected.delete(v);apply(selected.size===0?null:{kind,values:new Set(selected)});});
                        label.append(cb,document.createTextNode(v));list.append(label);
                    }
                    panel.append(list);
                }
                const clear=document.createElement('button');clear.type='button';clear.textContent='Clear filter';clear.style.marginTop='8px';
                clear.addEventListener('click',e=>{e.stopPropagation();apply(null);build();});panel.append(clear);
            };
            this._filterResetters.push(() => { btn.style.color='inherit'; close(); panel.replaceChildren(); });
            btn.addEventListener('click',()=>{
                if(!panel.hidden){close();return;}
                build();const rect=btn.getBoundingClientRect();
                panel.style.left=Math.max(4,Math.min(rect.left,window.innerWidth-260))+'px';
                panel.style.top=Math.max(4,Math.min(rect.bottom+4,window.innerHeight-330))+'px';
                panel.hidden=false;btn.setAttribute('aria-expanded','true');
            });
            document.addEventListener('click',e=>{if(!panel.contains(e.target)&&!btn.contains(e.target))close();});
            document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden){close();btn.focus();}});
            window.addEventListener('resize',close);
        }
    }

    _normalizeId(id) {
        return String(id || '').replace(/^!/, '').toLowerCase();
    }

    _matchesSource(packet) {
        if (!this._sourceIds.size) return true;
        const sender = this._sourceIds.has(this._normalizeId(packet.source_id));
        if (packet.protocol === 'lorawan') return this._sourceMode !== 'relay' && sender;
        const relay = Number(packet.relay_node || 0);
        const relayed = relay > 0 && [...this._sourceIds].some(id =>
            /^[0-9a-f]{8}$/.test(id) && parseInt(id.slice(-2), 16) === relay);
        return (this._sourceMode !== 'relay' && sender) ||
            (this._sourceMode !== 'sender' && relayed);
    }

    _installSourceFilter() {
        const th = [...(this._tbody?.closest('table')?.querySelectorAll('thead th') || [])]
            .find(el => el.textContent.trim().toLowerCase() === 'source');
        if (!th) return;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = 'Source ▾';
        button.style.cssText = 'background:none;border:0;color:inherit;font:inherit;cursor:pointer;padding:0';
        button.setAttribute('aria-expanded', 'false');
        th.replaceChildren(button);
        const panel = document.createElement('div');
        panel.hidden = true;
        panel.style.cssText = 'position:fixed;z-index:10000;width:min(320px,90vw);padding:10px;background:#172033;color:#e2e8f0;border:1px solid #475569;border-radius:6px;box-shadow:0 6px 20px #0006;font:13px sans-serif;text-align:left';
        document.body.appendChild(panel);
        const search = document.createElement('input');
        search.type = 'search';
        search.placeholder = 'Search name or Node ID...';
        search.style.cssText = 'width:100%;box-sizing:border-box;margin-bottom:8px;padding:6px';
        const mode = document.createElement('select');
        mode.style.cssText = 'width:100%;margin-bottom:8px';
        for (const [value,label] of [['both','Sender + Relay'],['sender','Sender'],['relay','Relay (last byte)']]) {
            mode.add(new Option(label,value));
        }
        const list = document.createElement('div');
        list.style.cssText = 'max-height:240px;overflow:auto';
        const clear = document.createElement('button');
        clear.type = 'button';
        clear.textContent = 'Clear filter';
        clear.style.marginTop = '8px';
        panel.append(search,mode,list,clear);
        const refresh = () => {
            const q = this._normalizeId(search.value.trim());
            const candidates = new Map();
            for (const n of this._nodes) {
                const id = this._normalizeId(n.node_id);
                if (id) candidates.set(id, [n.long_name,n.short_name,n.display_name].filter(Boolean).join(' '));
            }
            for (const p of this._packets) {
                const id = this._normalizeId(p.source_id);
                if (id && !candidates.has(id)) candidates.set(id,'');
            }
            for (const id of this._sourceIds) if (!candidates.has(id)) candidates.set(id,'');
            list.replaceChildren();
            for (const [id,name] of [...candidates].sort((a,b)=>(a[1]||a[0]).localeCompare(b[1]||b[0]))) {
                if (!(id+' '+name.toLowerCase()).includes(q)) continue;
                const label = document.createElement('label');
                label.style.cssText = 'display:flex;align-items:center;gap:6px;padding:4px;cursor:pointer;overflow-wrap:anywhere';
                const cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = this._sourceIds.has(id);
                cb.addEventListener('change', () => {
                    if (cb.checked) this._sourceIds.add(id); else this._sourceIds.delete(id);
                    apply();
                });
                label.append(cb,document.createTextNode((name ? name+' — ' : '')+(id.startsWith('lw:') ? this._shortId(id) : '!'+id)));
                list.append(label);
            }
            if (!list.childElementCount) list.textContent = 'No matching nodes';
        };
        const apply = () => {
            button.style.color = this._sourceIds.size ? '#22d3ee' : 'inherit';
            button.textContent = this._sourceIds.size ? 'Source ('+this._sourceIds.size+') ▾' : 'Source ▾';
            this._render();
        };
        const close = () => { panel.hidden = true; button.setAttribute('aria-expanded','false'); };
        this._filterResetters.push(() => {
            search.value = ''; mode.value = 'both';
            button.style.color = 'inherit'; button.textContent = 'Source ▾';
            refresh(); close();
        });
        button.addEventListener('click', () => {
            if (!panel.hidden) { close(); return; }
            refresh();
            const rect = button.getBoundingClientRect();
            panel.style.left = Math.max(4,Math.min(rect.left,window.innerWidth-330))+'px';
            panel.style.top = Math.max(4,Math.min(rect.bottom+4,window.innerHeight-360))+'px';
            panel.hidden = false;
            button.setAttribute('aria-expanded','true');
            search.focus();
        });
        search.addEventListener('input',refresh);
        mode.addEventListener('change',()=>{this._sourceMode=mode.value;apply();});
        clear.addEventListener('click',()=>{this._sourceIds.clear();search.value='';mode.value='both';this._sourceMode='both';refresh();apply();});
        document.addEventListener('click',e=>{if (!panel.contains(e.target)&&!button.contains(e.target)) close();});
        document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!panel.hidden){close();button.focus();}});
        window.addEventListener('resize',close);
    }

    _buildRow(packet) {
        const tr = document.createElement('tr');
        tr.classList.add('packet-row', 'packet-row--new');
        tr.addEventListener('animationend', () => tr.classList.remove('packet-row--new'));
        tr.innerHTML = this._rowHtml(packet);
        tr.addEventListener('click', () => this._openDetail(tr, packet));
        return tr;
    }

    _rowHtml(packet) {
        const time = this._formatTime(packet);
        const srcShort = this._nodeCell(packet.source_id, packet.protocol);
        const relayByte = packet.protocol === 'meshcore' || packet.protocol === 'lorawan' ? 0 : packet.relay_node || 0;
        const selfRelay = relayByte && packet.hop_start > 0 && packet.hop_start === packet.hop_limit && /^[0-9a-f]{8}$/.test(this._normalizeId(packet.source_id)) && parseInt(this._normalizeId(packet.source_id).slice(-2), 16) === Number(relayByte);
        const srcCell = relayByte && !selfRelay
            ? `${srcShort} <span class="relay-hop">↝ ${this._resolveRelay(relayByte)}</span>`
            : srcShort;
        const sig = packet.signal || {};
        const rawRssi = this.isMqtt(packet) ? null : sig.rssi != null ? sig.rssi : packet.rssi;
        const rawSnr = this.isMqtt(packet) ? null : sig.snr != null ? sig.snr : packet.snr;
        const rssiVal = this._displayRssi(rawRssi);
        const type = packet.packet_type || '--';
        const protocol = packet.protocol || 'meshtastic';
        const mcHops = packet.decoded_payload?.meshcore_hops;
        const hops = protocol === 'meshcore'
            ? (Number.isInteger(mcHops) && mcHops >= 0 && mcHops <= 63 ? String(mcHops) : '--')
            : packet.hop_start > 0
            ? `${packet.hop_start - packet.hop_limit}/${packet.hop_start}`
            : '--';
        const freqMhz = this.isMqtt(packet) ? null : sig.frequency_mhz || packet.frequency_mhz;
        const freq = freqMhz ? Number(freqMhz).toFixed(protocol === 'lorawan' ? 3 : 1) : '--';
        const sfVal = this.isMqtt(packet) ? null : sig.spreading_factor || packet.spreading_factor;
        const sf = sfVal ? `SF${sfVal}` : '--';
        return `
            <td>${time}</td>
            <td class="protocol-${protocol}">${protocol}${this.isMqtt(packet) ? ' <span style="color:#36d399;font-size:0.65rem;font-weight:600">MQTT</span>' : ''}</td>
            <td class="td-source">${srcCell}</td>
            <td>${this._nodeCell(packet.destination_id, packet.protocol)}</td>
            <td class="type-${type.replace(/[^a-zA-Z0-9_-]/g, '')}">${type}</td>
            <td class="${this._rssiClass(rssiVal)}">${rssiVal != null ? rssiVal : '--'}</td>
            <td>${rawSnr != null ? Number(rawSnr).toFixed(1) : '--'}</td>
            <td>${this._presetChip(packet)}</td>
            <td class="td-freq">${freq}</td>
            <td class="td-sf">${sf}</td>
            <td>${hops}</td>
            <td class="packet-details-cell type-${type.replace(/[^a-zA-Z0-9_-]/g, '')}">${this._esc(this._summarize(packet))}</td>
        `;
    }

    _formatTime(packet) {
        if (packet.rx_time) return new Date(packet.rx_time * 1000).toLocaleTimeString();
        if (packet.timestamp) return new Date(packet.timestamp).toLocaleTimeString();
        return new Date().toLocaleTimeString();
    }

    _presetChip(packet) {
        const preset = window.ModemPresetLabel
            ? ModemPresetLabel.fromPacket(packet)
            : null;
        if (!preset) return '<span class="packet-chip packet-chip--unknown">--</span>';
        return `<span class="packet-chip packet-chip--${preset.tone}">${preset.chip}</span>`;
    }

    _openDetail(tr, packet) {
        if (!window.PacketDetailModal) return;

        if (this._onFocus) this._onFocus(packet.protocol === 'lorawan' ? null : packet.source_id);

        window.PacketDetailModal.show(packet, {
            formatNodeId: (id) => this._nodeLabel(id, packet.protocol, true),
            shortNodeId: (id) => this._nodeLabel(id, packet.protocol),
            formatRelay: (byte) => this._relayLabel(byte, true),
            selectedRow: tr,
            onClose: () => {
                if (this._onFocus) this._onFocus(null);
            },
        });
    }

    _summarize(packet) {
        if (packet.protocol === 'lorawan') {
            const h = packet.header || {};
            return [h.fcnt16 != null ? 'FCnt16=' + h.fcnt16 : '',
                h.fport != null ? 'FPort=' + h.fport : '',
                packet.if_chain != null ? 'IF' + packet.if_chain : '',
                packet.size != null ? packet.size + ' B' : ''].filter(Boolean).join(' · ') || '--';
        }
        const p = packet.decoded_payload;
        if (!p) return '--';

        switch (packet.packet_type) {
            case 'text': return p.text || '--';
            case 'position': {
                const parts = [];
                if (p.latitude != null) parts.push(`${p.latitude.toFixed(4)}`);
                if (p.longitude != null) parts.push(`${p.longitude.toFixed(4)}`);
                if (p.altitude != null) parts.push(`alt ${p.altitude}m`);
                return parts.join(', ') || '--';
            }
            case 'nodeinfo':
                return [p.long_name, p.short_name, p.hw_model].filter(Boolean).join(' ') || (packet.protocol === 'meshcore' && p.advertisement ? 'Advertisement' : '--');
            case 'telemetry': {
                const parts = [];
                if (p.battery_level != null) {
                    // Credit: javastraat/meshpoint 29368c0
                    parts.push(p.battery_level === 101
                        ? 'batt=powered'
                        : `batt=${p.battery_level}%`);
                }
                if (p.voltage != null) parts.push(`${Number(p.voltage).toFixed(1)}V`);
                if (p.temperature != null) {
                    const t = window.MeshpointDisplayUnits
                        ? window.MeshpointDisplayUnits.formatTemperature(p.temperature)
                        : `${Number(p.temperature).toFixed(0)}°C`;
                    if (t) parts.push(t);
                }
                return parts.join(' ') || '--';
            }
            default: return '--';
        }
    }

    _rssiClass(val) {
        if (val == null) return '';
        const n = Number(val);
        if (!Number.isFinite(n) || n >= 0) return '';
        if (n >= -90) return 'rssi-good';
        if (n >= -110) return 'rssi-mid';
        return 'rssi-bad';
    }

    _displayRssi(rawRssi) {
        if (rawRssi == null) return null;
        const n = Number(rawRssi);
        if (!Number.isFinite(n) || n >= 0) return null;
        return n.toFixed(0);
    }

    _displaySnr(rawRssi, rawSnr) {
        if (rawSnr == null) return '--';
        const snr = Number(rawSnr);
        if (!Number.isFinite(snr)) return '--';
        const rssi = rawRssi == null ? null : Number(rawRssi);
        if (snr === 0 && (rssi == null || !Number.isFinite(rssi) || rssi >= 0)) {
            return '--';
        }
        return snr.toFixed(1);
    }

    _nodeLabel(id, protocol = 'meshtastic', long = false) {
        const normalized = this._normalizeId(id);
        const n = this._nodeById.get((protocol || 'meshtastic') + ':' + normalized);
        const short = this._shortId(id);
        if (!n || normalized === 'ffffffff' || normalized === 'ffff') return short;
        const name = long ? (n.long_name || n.short_name) : (n.short_name || n.long_name);
        return name ? String(name) + (long || String(name).toLowerCase() === short.toLowerCase() ? '' : ' (' + short + ')') : short;
    }

    _nodeCell(id, protocol) {
        const label = this._nodeLabel(id, protocol);
        return '<span title="' + this._esc(String(id || '--')).replace(/"/g, '&quot;') + '">' + this._esc(label) + '</span>';
    }

    _relayLabel(relayByte, long = false) {
        const key = Number(relayByte).toString(16).padStart(2, '0');
        const candidates = this._nodeByLastByte.get(key);
        if (candidates?.size === 1) {
            const id = [...candidates][0];
            return this._nodeLabel(id, 'meshtastic', long) + (long ? ' (!' + id + ')' : '');
        }
        return '0x' + key.toUpperCase() + (candidates?.size > 1 ? ' (ambiguous)' : '');
    }

    _resolveRelay(relayByte) {
        return this._esc(this._relayLabel(relayByte));
    }

    _shortId(id) {
        if (!id) return '--';
        if (id.startsWith('lw:')) {
            const [, kind, value] = id.split(':');
            return (kind.toLowerCase() === 'deveui' ? 'DevEUI' : 'DevAddr') + ':' + value.toUpperCase();
        }
        if (id === 'ffffffff' || id === 'ffff') return 'BCAST';
        return id.length > 6 ? `!${id.slice(-4)}` : id;
    }

    _esc(str) {
        const el = document.createElement('span');
        el.textContent = str;
        return el.innerHTML;
    }
}
