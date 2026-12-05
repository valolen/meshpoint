/** Settings → System: shared display settings. */
class MeshpointDisplayForm {
    constructor(rootEl) {
        this.root = rootEl;
        this._statusEl = rootEl.querySelector('[data-display-units-status]');
        this._tempInputs = Array.from(rootEl.querySelectorAll('[data-display-temp]'));
        this._distInputs = Array.from(rootEl.querySelectorAll('[data-display-distance]'));
        this._text = rootEl.querySelector('[data-sidebar-custom-text]');
        this._saveText = rootEl.querySelector('[data-sidebar-save]');
        this._busy = false;
        this._dirty = false;
        this._text.addEventListener('input', () => {this._dirty = true;});
        this._saveText.addEventListener('click', () => this._save({sidebar_custom_text:this._text.value}, true));
        this._tempInputs.forEach(el => el.addEventListener('change', () => this._save({temperature:el.value})));
        this._distInputs.forEach(el => el.addEventListener('change', () => this._save({distance:el.value})));
        window.MeshpointDisplayUnits.onChange(() => this._sync());
        this._sync();
    }
    _sync() {
        const units = window.MeshpointDisplayUnits;
        const prefs = units.getPrefs();
        const disabled = this._busy || !units.isLoaded() || window.meshpointReadOnly !== false;
        this._tempInputs.forEach(el => {el.checked = el.value === prefs.temperature; el.disabled = disabled;});
        this._distInputs.forEach(el => {el.checked = el.value === prefs.distance; el.disabled = disabled;});
        if (!this._dirty) this._text.value = prefs.sidebar_custom_text;
        this._text.disabled = this._saveText.disabled = disabled;
    }
    async _save(next, text = false) {
        if (this._busy) return;
        this._busy = true;
        this._sync();
        const ok = await window.MeshpointDisplayUnits.savePrefs(next);
        if (ok && text) this._dirty = false;
        this._busy = false;
        this._sync();
        this._statusEl.dataset.kind = ok ? 'success' : 'error';
        this._statusEl.textContent = ok ? 'Saved on device. No restart required.' : 'Save failed. Settings were not confirmed.';
    }
}
window.MeshpointDisplayForm = MeshpointDisplayForm;
