/** Server-owned display settings. Telemetry storage is unchanged. */
(function () {
const CHANGE_EVENT = 'meshpoint:display-units';
try { localStorage.removeItem('meshpoint.displayUnits'); } catch (_) {}
let _prefs = {temperature:'celsius', distance:'metric', sidebar_custom_text:''};
let version = 0, serial = 0, saving = false, loaded = false;
function apply(data) {
    if (!['celsius','fahrenheit'].includes(data.temperature_unit) ||
        !['metric','imperial'].includes(data.distance_unit) ||
        typeof data.sidebar_custom_text !== 'string') throw Error('Invalid display settings');
    const next = {temperature:data.temperature_unit, distance:data.distance_unit,
                  sidebar_custom_text:data.sidebar_custom_text};
    const changed = !loaded || Object.keys(next).some(k => next[k] !== _prefs[k]);
    _prefs = next;
    loaded = true;
    const label = next.sidebar_custom_text || 'Meshpoint';
    const el = document.getElementById('sidebar-device-name');
    if (el) { el.textContent = label; el.title = label; }
    if (window.tabTitleTelemetry) window.tabTitleTelemetry.setBaseTitle(label);
    else document.title = label;
    if (changed) window.dispatchEvent(new CustomEvent(CHANGE_EVENT, {detail:{..._prefs}}));
}
class MeshpointDisplayUnits {
    static getPrefs() { return {..._prefs}; }
    static isLoaded() { return loaded; }
    static async refresh() {
        const token = ++serial, start = version;
        try {
            const res = await fetch('/api/config/display', {cache:'no-store'});
            if (!res.ok) return false;
            const data = await res.json();
            if (token !== serial || start !== version || saving) return false;
            apply(data);
            return true;
        } catch (_) { return false; }
    }
    static async savePrefs(next) {
        if (!loaded || saving || window.meshpointReadOnly !== false) return false;
        saving = true; version++;
        try {
            const body = {};
            if ('temperature' in next) body.temperature_unit = next.temperature;
            if ('distance' in next) body.distance_unit = next.distance;
            if ('sidebar_custom_text' in next) body.sidebar_custom_text = next.sidebar_custom_text;
            const res = await fetch('/api/config/display', {
                method:'PUT', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
            });
            if (!res.ok) throw Error('HTTP ' + res.status);
            apply(await res.json());
            return true;
        } catch (_) { return false; }
        finally { saving = false; version++; }
    }

    static onChange(handler) {
        window.addEventListener(CHANGE_EVENT, handler);
        return () => window.removeEventListener(CHANGE_EVENT, handler);
    }

    /** @param {number|null|undefined} celsius */
    static formatTemperature(celsius) {
        if (celsius == null || Number.isNaN(Number(celsius))) return null;
        const c = Number(celsius);
        if (_prefs.temperature === 'celsius') {
            return `${c.toFixed(1)}\u00B0C`;
        }
        return `${(c * 9 / 5 + 32).toFixed(1)}\u00B0F`;
    }

    /** @param {number|null|undefined} meters */
    static formatAltitude(meters) {
        if (meters == null || Number.isNaN(Number(meters))) return null;
        const m = Number(meters);
        if (_prefs.distance === 'metric') {
            return `${Math.round(m)} m`;
        }
        return `${Math.round(m * 3.28084)} ft`;
    }

    /** @param {number|null|undefined} km */
    static formatDistanceKm(km) {
        if (km == null || Number.isNaN(Number(km))) return null;
        const k = Number(km);
        if (_prefs.distance === 'metric') {
            return k < 1 ? `${Math.round(k * 1000)} m` : `${k.toFixed(k < 10 ? 1 : 0)} km`;
        }
        const mi = k * 0.621371;
        if (mi < 0.1) return `${Math.round(k * 1000 * 3.28084)} ft`;
        return `${mi.toFixed(mi < 10 ? 1 : 0)} mi`;
    }

    /** Temperature in Celsius for dew-point math. */
    static temperatureCelsiusForCalc(displayedOrStoredC) {
        return Number(displayedOrStoredC);
    }

    static temperatureUnitLabel() {
        return _prefs.temperature === 'celsius' ? 'C' : 'F';
    }

    /** Grid step for approximate location privacy (2-decimal lat/lon). */
    static get APPROXIMATE_LOCATION_PRIVACY_KM() {
        return 1.1;
    }

    /** Select option label for approximate MQTT/mesh location privacy. */
    static approximateLocationOptionLabel() {
        const dist = MeshpointDisplayUnits.formatDistanceKm(
            MeshpointDisplayUnits.APPROXIMATE_LOCATION_PRIVACY_KM,
        );
        return dist ? `Approximate (~${dist})` : 'Approximate (reduced precision)';
    }
}

window.MeshpointDisplayUnits = MeshpointDisplayUnits;

})();
