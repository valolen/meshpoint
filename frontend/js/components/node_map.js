/**
 * Leaflet map with marker clustering for the local Meshpoint dashboard.
 * Displays the Meshpoint device and captured nodes with protocol-colored markers.
 */

const MAP_VIEW_STORAGE_KEY = 'meshpoint.nodeMap.view';
const MAP_DEFAULT_CENTER = [39.8, -98.5];
const MAP_DEFAULT_ZOOM = 4;

class NodeMap {
    constructor(containerId) {
        this._containerId = containerId;
        this._map = null;
        this._markerGroup = null;
        this._deviceMarker = null;
        this._markers = {};
        this._initialized = false;
        this._hasFitBounds = false;
        this._init();
    }

    _init() {
        const el = document.getElementById(this._containerId);
        if (!el) return;

        this._map = L.map(this._containerId, {
            zoomControl: true,
            scrollWheelZoom: true,
        });

        const savedView = this._loadSavedView();
        if (savedView) {
            this._map.setView(savedView.center, savedView.zoom);
            // Honor the user's saved view; skip the first-load auto-fit.
            this._hasFitBounds = true;
        } else {
            this._map.setView(MAP_DEFAULT_CENTER, MAP_DEFAULT_ZOOM);
        }

        window.createMapTileLayer(this._map);

        this._wireResizeRecalc();

        this._topologyLayer = L.layerGroup();
        this._topologyVisible = false;
        this._focusLine = null;

        this._markerGroup = L.layerGroup();
        this._map.addLayer(this._markerGroup);

        this._nodeNames = L.layerGroup().addTo(this._map);
        this._deviceNames = L.layerGroup().addTo(this._map);
        this._coverageLayer = L.layerGroup();
        this._map.on('moveend zoomend overlayadd', () => this._declutterNames());
        const overlays = { 'Coverage samples': this._coverageLayer, 'Topology': this._topologyLayer, 'Meshpoint Names': this._deviceNames, 'Node Names': this._nodeNames };
        const legend = L.control({position:'bottomleft'});
        legend.onAdd = () => {
            const el = L.DomUtil.create('div', 'axon-map-legend');
            el.style.cssText = 'background:#172231;color:#aabbd0;border:1px solid #35465d;border-radius:6px;padding:8px 10px;font-size:11px;line-height:1.6';
            el.innerHTML = '<strong>LEGEND</strong><br><span style="color:#00e5a0">●</span> Meshpoint<br><span style="color:#00d5c7">●</span> Meshtastic<br><span style="color:#a78bfa">◆</span> MeshCore<br><span style="color:#778395">●</span> Not heard in 2h<br>↔ Router / repeater<br>⌖ Tracker · ◇ Sensor<br>● Client / other<br><strong>Coverage samples</strong><br><span style="color:#00e5a0">○</span> ≥ −90 dBm<br><span style="color:#eab308">○</span> −110 to −90 dBm<br><span style="color:#ef4444">○</span> Below −110 dBm';
            const body = L.DomUtil.create('div', 'axon-map-legend-body');
            body.innerHTML = el.innerHTML;
            el.replaceChildren();
            // Bottom-left control: keep the toggle at the bottom, so opening
            // the content never moves the close target up behind other controls.
            el.appendChild(body);
            const toggle = L.DomUtil.create('button', 'axon-map-legend-toggle', el);
            toggle.type = 'button';
            const setOpen = (open) => {
                el.classList.toggle('axon-map-legend--open', open);
                toggle.textContent = open ? 'Close legend ×' : 'Legend';
                toggle.setAttribute('aria-expanded', String(open));
            };
            setOpen(false);
            toggle.addEventListener('click', (event) => {
                event.preventDefault();
                event.stopPropagation();
                setOpen(!el.classList.contains('axon-map-legend--open'));
            });
            L.DomEvent.disableClickPropagation(el);
            L.DomEvent.disableScrollPropagation(el);
            return el;
        };
        legend.addTo(this._map);
        const phoneLayout = window.matchMedia('(max-width: 767px)');
        const layerControl = L.control.layers(null, overlays, {
            position: 'topright', collapsed: phoneLayout.matches,
        }).addTo(this._map);
        // Recreate only the controls on orientation/breakpoint changes,
        // preserving the actual overlay layers and their checked state.
        let currentLayerControl = layerControl;
        phoneLayout.addEventListener('change', () => {
            currentLayerControl.remove();
            currentLayerControl = L.control.layers(null, overlays, {
                position: 'topright', collapsed: phoneLayout.matches,
            }).addTo(this._map);
            legend.getContainer()?.classList.remove('axon-map-legend--open');
            const legendToggle = legend.getContainer()?.querySelector('button');
            if (legendToggle) {
                legendToggle.textContent = 'Legend';
                legendToggle.setAttribute('aria-expanded', 'false');
            }
        });

        this._map.on('overlayadd', (e) => {
            if (e.layer === this._topologyLayer) {
                this._topologyVisible = true;
                this._loadTopology();
            }
        });
        this._map.on('overlayremove', (e) => {
            if (e.layer === this._topologyLayer) {
                this._topologyVisible = false;
            }
        });

        this._initialized = true;

        this._map.on('moveend', () => this._saveCurrentView());
        this._map.on('zoomend', () => this._saveCurrentView());

        if (window.MeshpointNodeFavorites) {
            window.MeshpointNodeFavorites.onChange(() => {
                if (this._lastNodes) {
                    this.loadNodes(this._lastNodes, this._lastDevice);
                }
            });
        }

        document.addEventListener('meshpoint:nodeCardsFilter', () => {
            if (this._lastNodes) {
                this.loadNodes(this._lastNodes, this._lastDevice);
            }
        });
        document.addEventListener('meshpoint:radioView', () => {
            if (this._lastNodes) {
                this.loadNodes(this._lastNodes, this._lastDevice);
            }
        });
    }

    _nodesForMapMarkers(nodes) {
        let out = nodes;
        if (window.MeshpointNodeCardsSort) {
            const hop = window.MeshpointNodeCardsSort.readSavedFilter();
            if (hop !== 'all') {
                out = window.MeshpointNodeCardsSort.applyFilter(out, hop);
            }
            out = window.MeshpointNodeCardsSort.applyOnlineFilter(out);
        }
        if (window.MeshpointRadioViewFilter) {
            const key = MeshpointRadioViewFilter.current();
            out = out.filter((n) => MeshpointRadioViewFilter.matchesNode(n, key));
        }
        return out;
    }

    _loadSavedView() {
        try {
            const raw = localStorage.getItem(MAP_VIEW_STORAGE_KEY);
            if (!raw) return null;
            const parsed = JSON.parse(raw);
            const lat = Number(parsed.lat);
            const lon = Number(parsed.lon);
            const zoom = Number(parsed.zoom);
            if (!Number.isFinite(lat) || !Number.isFinite(lon) || !Number.isFinite(zoom)) {
                return null;
            }
            if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
            if (zoom < 0 || zoom > 19) return null;
            return { center: [lat, lon], zoom };
        } catch (_e) {
            return null;
        }
    }

    _saveCurrentView() {
        if (!this._map) return;
        try {
            const c = this._map.getCenter();
            localStorage.setItem(MAP_VIEW_STORAGE_KEY, JSON.stringify({
                lat: c.lat,
                lon: c.lng,
                zoom: this._map.getZoom(),
            }));
        } catch (_e) {
            /* private mode / quota -- best-effort persistence */
        }
    }

    loadNodes(nodes, device) {
        if (!this._initialized) return;

        this._lastNodes = nodes;
        this._lastDevice = device;
        if (window.MeshpointRadioViewFilter) {
            MeshpointRadioViewFilter.noteNodes(nodes);
        }

        const openNodeId = Object.keys(this._markers).find(id => this._markers[id].isPopupOpen?.());
        this.clearFocusLine();
        this._markerGroup.clearLayers();
        this._nodeNames.clearLayers();
        this._coverageLayer.clearLayers();
        this._deviceNames.clearLayers();
        this._markers = {};

        const bounds = [];

        if (device && device.latitude && device.longitude) {
            this._addDeviceMarker(device);
            this._addMapName(this._deviceNames, [device.latitude, device.longitude], device.device_name || 'Meshpoint', '#00e5a0', this._deviceMarker);
            bounds.push([device.latitude, device.longitude]);
        }

        const mapNodes = this._nodesForMapMarkers(nodes);
        for (const n of mapNodes) {
            const lat = n.latitude;
            const lon = n.longitude;
            if (lat == null || lon == null) continue;

            bounds.push([lat, lon]);
            this._addNodeMarker(n);
            const rssi = n.rssi ?? n.latest_rssi;
            if (Number.isFinite(Number(rssi)) && rssi != null && Number(n.hops) === 0) {
                const color = rssi >= -90 ? '#00e5a0' : rssi >= -110 ? '#eab308' : '#ef4444';
                L.circleMarker([lat,lon], {radius:12,color,weight:1,fillOpacity:0.12,interactive:false}).addTo(this._coverageLayer);
            }
        }

        if (!this._hasFitBounds && bounds.length > 0) {
            if (bounds.length > 1) {
                this._map.fitBounds(bounds, { padding: [40, 40], maxZoom: 14 });
            } else {
                this._map.setView(bounds[0], 13);
            }
            this._hasFitBounds = true;
        }

        if (openNodeId && this._markers[openNodeId]) this._markers[openNodeId].openPopup();
        if (this._topologyVisible) {
            this._loadTopology();
        }
        requestAnimationFrame(() => this._declutterNames());
    }

    _addDeviceMarker(device) {
        if (this._deviceMarker) {
            const cur = this._deviceMarker.getLatLng();
            if (
                Math.abs(cur.lat - device.latitude) < 1e-6
                && Math.abs(cur.lng - device.longitude) < 1e-6
            ) {
                return;  // position unchanged; preserve existing marker + open popup
            }
            this._map.removeLayer(this._deviceMarker);
        }

        this._deviceMarker = L.marker([device.latitude, device.longitude], {
            icon: L.divIcon({
                html: '<div style="width:16px;height:16px;border-radius:50%;background:#00e5a0;border:2px solid #a7ffdf;box-shadow:0 0 0 7px #00e5a033,0 0 12px #00e5a0"></div>',
                className: '',
                iconSize: [16, 16],
                iconAnchor: [8, 8],
            }),
            zIndexOffset: 1000,
        });

        this._deviceMarker.bindPopup(() => this._nodePopup(this._lastDevice || device, true), {className:'axon-map-popup',maxWidth:300,minWidth:220});

        this._bindNameHover(this._deviceMarker, () => (this._lastDevice || device).device_name || 'Meshpoint');
        this._deviceMarker.addTo(this._map);
    }

    _declutterNames() {
        const occupied = [];
        for (const layer of [this._deviceNames, this._nodeNames]) {
            if (!layer || !this._map.hasLayer(layer)) continue;
            layer.eachLayer(marker => {
                const el = marker.getElement()?.firstElementChild;
                if (!el) return;
                el.style.visibility = 'visible';
                const r = el.getBoundingClientRect();
                if (occupied.some(b => r.left < b.right+3 && r.right+3 > b.left && r.top < b.bottom+2 && r.bottom+2 > b.top)) el.style.visibility = 'hidden';
                else occupied.push(r);
            });
        }
    }

    _bindNameHover(marker, getName) {
        marker.on('mouseover', () => {
            if (marker.isPopupOpen()) return;
            const label = marker._axonNameLabel;
            const element = label?.getElement()?.firstElementChild;
            // Do not duplicate a permanent name that is already visible.
            if (label && this._map.hasLayer(label) && element &&
                    element.style.visibility !== 'hidden') return;
            const content = document.createElement('span');
            content.textContent = getName();
            if (marker._axonHoverTooltip) marker._axonHoverTooltip.remove();
            marker._axonHoverTooltip = L.tooltip({direction:'top', offset:[0,-6],
                className:'axon-node-hover', opacity:1, interactive:false})
                .setLatLng(marker.getLatLng()).setContent(content).addTo(this._map);
        });
        marker.on('mouseout popupopen remove', () => {
            marker._axonHoverTooltip?.remove();
            marker._axonHoverTooltip = null;
        });
    }

    _addMapName(layer, position, name, color, targetMarker) {
        const label = L.marker(position, {
            interactive: true, keyboard: false, bubblingMouseEvents: false,
            icon:L.divIcon({className:'',iconSize:[0,0],iconAnchor:[-12,9],
                html:'<span style="display:inline-block;white-space:nowrap;background:#111b2b;border:1px solid #30445b;border-radius:3px;padding:2px 5px;font:11px monospace;cursor:pointer;color:'+color+'">'+this._esc(name)+'</span>'})
        });
        // Use the original marker's popup, not a second copy attached to the label.
        label.on('click', event => {
            if (event.originalEvent) L.DomEvent.stopPropagation(event.originalEvent);
            if (targetMarker && this._map.hasLayer(targetMarker)) targetMarker.openPopup();
        });
        if (targetMarker) targetMarker._axonNameLabel = label;
        layer.addLayer(label);
    }

    setNodePopupActions(actions) {
        this._popupActions = actions;
    }

    _nodePopup(n, local = false) {
        const root = document.createElement('div');
        root.className = 'axon-node-popup';
        const add = (parent, tag, cls, value) => {
            const el = document.createElement(tag);
            if (cls) el.className = cls;
            if (value != null) el.textContent = String(value);
            parent.appendChild(el);
            return el;
        };
        const head = add(root, 'div', 'anp-head');
        const name = n.long_name || n.name || n.device_name || n.node_id || 'Meshpoint';
        add(head, 'span', 'anp-avatar', n.short_name || String(name).slice(0,4).toUpperCase());
        const identity = add(head, 'div', 'anp-identity');
        const title = add(identity, 'button', 'anp-name', name + ' ›');
        title.type = 'button';
        title.title = 'Open node details';
        const open = event => {
            event.preventDefault();
            event.stopPropagation();
            this._popupActions?.open?.(n, local);
            this._map.closePopup();
        };
        title.addEventListener('click', open);
        add(identity, 'div', 'anp-id', n.node_id ? ((n.protocol || 'meshtastic') === 'meshtastic' ? '!' + String(n.node_id).replace(/^!/, '') : n.node_id) : 'Local Meshpoint');
        const meta = add(root, 'div', 'anp-meta');
        const heard = n.last_heard || n.last_seen;
        const active = local || window.MeshpointNodeCardsSort.isOnline(heard);
        add(meta, 'span', active ? 'anp-online' : 'anp-offline', local ? '● Local' : active ? '● Online' : '● Not heard in 2h');
        const preset = window.ModemPresetLabel?.fromNode(n);
        add(meta, 'span', '', [local ? 'Meshpoint' : (n.protocol || 'meshtastic'), preset?.name].filter(Boolean).join(' · '));
        const rows = add(root, 'div', 'anp-rows');
        const row = (key, value) => {
            if (value == null || value === '') return;
            const line = add(rows, 'div', 'anp-row');
            add(line, 'span', 'anp-key', key);
            add(line, 'span', 'anp-value', value);
        };
        const num = (v, digits, suffix) => v != null && Number.isFinite(Number(v)) ? Number(v).toFixed(digits) + suffix : null;
        row('Hardware', n.hardware_model != null ? this._popupActions?.hardware?.(n.hardware_model) ?? n.hardware_model : null);
        row('Role', n.role != null ? this._popupActions?.role?.(n.role) ?? n.role : null);
        if (!local) {
            row('Last heard', this._formatRelativeTime(heard));
            if (n.latest_capture_source === 'mqtt') row('Last source', 'MQTT');
            row('RSSI / SNR', [num(n.latest_rssi ?? n.rssi,0,' dBm'),num(n.latest_snr ?? n.snr,1,' dB')].filter(Boolean).join(' / '));
            row('Hops', n.latest_hops ?? n.hops);
        }
        row('Altitude', num(n.altitude,0,' m'));
        const lat = num(n.latitude,4,''), lon = num(n.longitude,4,'');
        if (lat != null && lon != null) row('Position', lat + ', ' + lon);
        return root;
    }

    _addNodeMarker(n) {
        const isMeshtastic = (n.protocol || 'meshtastic') === 'meshtastic';
        const heard = n.last_heard || n.last_seen;
        const isRecent = heard && (Date.now() - new Date(heard).getTime()) < 60000;
        const isFav = !!(window.MeshpointNodeFavorites && window.MeshpointNodeFavorites.has(n.node_id));
        const preset = window.ModemPresetLabel ? ModemPresetLabel.fromNode(n) : null;
        let extra = '';
        if (isRecent) extra += ' node-marker-wrap--recent';
        if (isFav) extra += ' node-marker-wrap--fav';
        const active = window.MeshpointNodeCardsSort.isOnline(heard);
        const color = !active ? '#778395' : isMeshtastic ? '#00d5c7' : '#a78bfa';
        const role = Number(n.role);
        const glyph = !isMeshtastic ? '◆' : [2,3,4,11].includes(role) ? '↔' : role === 5 ? '⌖' : role === 6 ? '◇' : '●';
        const html = '<div class="node-marker-wrap'+extra+'" style="color:'+color+';font-size:15px;line-height:16px;text-shadow:0 0 3px #000">'+glyph+'</div>';
        const marker = L.marker([n.latitude, n.longitude], {
            icon: L.divIcon({
                html,
                className: '',
                iconSize: [28, 16],
                iconAnchor: [6, 8],
            }),
        });
        marker._meshpointKind = 'wrap';

        const name = n.long_name || n.name || n.node_id || '--';
        marker.bindPopup(() => this._nodePopup(n), {className:'axon-map-popup', maxWidth:300, minWidth:220});
        this._bindNameHover(marker, () => name);

        this._markerGroup.addLayer(marker);
        this._markers[n.node_id] = marker;
        this._addMapName(this._nodeNames, [n.latitude,n.longitude], name, color, marker);
    }

    _formatRelativeTime(timestamp) {
        if (!timestamp) return 'unknown';
        const t = new Date(timestamp).getTime();
        if (Number.isNaN(t)) return 'unknown';
        const diffMs = Date.now() - t;
        if (diffMs < 0) return 'just now';
        const sec = Math.floor(diffMs / 1000);
        if (sec < 60) return `${sec}s ago`;
        const min = Math.floor(sec / 60);
        if (min < 60) return `${min}m ago`;
        const hr = Math.floor(min / 60);
        if (hr < 24) return `${hr}h ago`;
        const days = Math.floor(hr / 24);
        return `${days}d ago`;
    }

    drawFocusLine(sourceNodeId) {
        this.clearFocusLine();
        if (!this._initialized || !this._deviceMarker) return;
        const srcMarker = this._markers[sourceNodeId];
        if (!srcMarker) return;

        this._focusLine = L.polyline(
            [srcMarker.getLatLng(), this._deviceMarker.getLatLng()],
            { color: '#f59e0b', weight: 3, opacity: 0.9 }
        ).addTo(this._map);
    }

    clearFocusLine() {
        if (this._focusLine) {
            this._map.removeLayer(this._focusLine);
            this._focusLine = null;
        }
    }

    centerOn(lat, lng, zoom = 15) {
        if (this._map) this._map.flyTo([lat, lng], zoom);
    }

    _wireResizeRecalc() {
        if (!this._map) return;

        requestAnimationFrame(() => {
            if (this._map) this._map.invalidateSize();
        });

        let resizeTimer = null;
        const recalc = () => {
            if (!this._map) return;
            this._map.invalidateSize();
        };

        window.addEventListener('resize', () => {
            if (resizeTimer) clearTimeout(resizeTimer);
            resizeTimer = setTimeout(recalc, 150);
        });

        document.addEventListener('sidebar:routeActivated', (event) => {
            if (event.detail && event.detail.route === 'dashboard') {
                requestAnimationFrame(recalc);
            }
        });

        if (typeof ResizeObserver === 'function') {
            const el = document.getElementById(this._containerId);
            if (el) {
                this._resizeObserver = new ResizeObserver(() => {
                    if (resizeTimer) clearTimeout(resizeTimer);
                    resizeTimer = setTimeout(recalc, 150);
                });
                this._resizeObserver.observe(el);
            }
        }
    }

    updateFromPacket(packet) {
        if (!packet.source_id || !this._initialized) return;
        this._stampNodeModem(packet);
        const marker = this._markers[packet.source_id];
        if (!marker) return;

        const wrap = marker.getElement()?.querySelector('.node-marker-wrap');
        if (wrap) wrap.classList.add('node-marker-wrap--recent');
        this._drawPacketLine(marker);
        setTimeout(() => {
            const wrap2 = marker.getElement()?.querySelector('.node-marker-wrap');
            if (wrap2) wrap2.classList.remove('node-marker-wrap--recent');
        }, 5000);
    }

    _stampNodeModem(packet) {
        if (!this._lastNodes) return;
        const node = this._lastNodes.find((n) => n.node_id === packet.source_id);
        if (!node) return;
        const sig = packet.signal || {};
        const sf = sig.spreading_factor ?? packet.spreading_factor;
        const bw = sig.bandwidth_khz ?? packet.bandwidth_khz;
        if (sf != null) node.latest_spreading_factor = sf;
        if (bw != null) node.latest_bandwidth_khz = bw;
        if (packet.protocol) node.protocol = packet.protocol;
    }

    _drawPacketLine(sourceMarker) {
        if (!this._deviceMarker) return;
        const deviceLatLng = this._deviceMarker.getLatLng();
        const nodeLatLng = sourceMarker.getLatLng();

        const line = L.polyline([nodeLatLng, deviceLatLng], {
            color: '#00e5a0',
            weight: 2,
            opacity: 0.8,
            dashArray: '6, 4',
            className: 'packet-line',
        }).addTo(this._map);

        let opacity = 0.8;
        const fade = setInterval(() => {
            opacity -= 0.1;
            if (opacity <= 0) {
                clearInterval(fade);
                this._map.removeLayer(line);
            } else {
                line.setStyle({ opacity });
            }
        }, 200);
    }

    _showTopologyMapHint(show) {
        let el = document.getElementById('map-topology-hint');
        if (!el && this._map) {
            el = document.createElement('div');
            el.id = 'map-topology-hint';
            el.className = 'map-topology-hint';
            el.hidden = true;
            this._map.getContainer().appendChild(el);
        }
        if (!el) return;
        if (show) {
            el.textContent =
                'Links need GPS on both endpoints. Open the Topology tab for the logical graph.';
            el.hidden = false;
        } else {
            el.hidden = true;
        }
    }

    async _loadTopology() {
        try {
            const res = await fetch('/api/analytics/topology?hours=24');
            const data = await res.json();
            const links = Array.isArray(data) ? data : (data.edges || []);
            this._topologyLayer.clearLayers();

            let drawn = 0;
            for (const link of links) {
                const srcMarker = this._markers[link.source];
                const tgtMarker = this._markers[link.target];
                if (!srcMarker || !tgtMarker) continue;

                const line = L.polyline(
                    [srcMarker.getLatLng(), tgtMarker.getLatLng()],
                    {
                        color: '#f59e0b',
                        weight: 1.5,
                        opacity: 0.6,
                        dashArray: '4, 4',
                    },
                );

                const rssiLabel = link.rssi != null ? `RSSI: ${link.rssi} dBm` : '';
                const snrLabel = link.snr != null ? `SNR: ${link.snr} dB` : '';
                const tooltip = [
                    `${link.source} ↔ ${link.target}`,
                    rssiLabel, snrLabel,
                ].filter(Boolean).join('<br>');
                line.bindTooltip(tooltip);

                this._topologyLayer.addLayer(line);
                drawn += 1;
            }
            this._showTopologyMapHint(
                this._topologyVisible && links.length > 0 && drawn === 0,
            );
        } catch (e) {
            console.error('Topology load failed:', e);
            this._showTopologyMapHint(false);
        }
    }

    _esc(str) {
        const el = document.createElement('span');
        el.textContent = str;
        return el.innerHTML;
    }
}

