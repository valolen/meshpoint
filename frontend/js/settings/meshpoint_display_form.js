/** Settings → System: shared display settings, saved together. */
class MeshpointDisplayForm {
    constructor(rootEl) {
        this.root = rootEl;
        this._statusEl = rootEl.querySelector('[data-display-units-status]');
        this._tempInputs = Array.from(rootEl.querySelectorAll('[data-display-temp]'));
        this._distInputs = Array.from(rootEl.querySelectorAll('[data-display-distance]'));
        this._text = rootEl.querySelector('[data-sidebar-custom-text]');
        this._saveButton = rootEl.querySelector('[data-sidebar-save]');
        this._busy = false;
        this._dirty = false;
        const markDirty = () => {
            this._dirty = true;
            this._statusEl.dataset.kind = 'pending';
            this._statusEl.textContent = 'Unsaved changes.';
        };
        this._text.addEventListener('input', markDirty);
        [...this._tempInputs, ...this._distInputs].forEach(el => el.addEventListener('change', markDirty));
        this._saveButton.addEventListener('click', () => this._save());
        window.MeshpointDisplayUnits.onChange(() => this._sync());
        this._sync();
    }
    _sync() {
        const units = window.MeshpointDisplayUnits;
        const prefs = units.getPrefs();
        const disabled = this._busy || !units.isLoaded() || window.meshpointReadOnly !== false;
        if (!this._dirty) {
            this._tempInputs.forEach(el => {el.checked = el.value === prefs.temperature;});
            this._distInputs.forEach(el => {el.checked = el.value === prefs.distance;});
            this._text.value = prefs.sidebar_custom_text;
        }
        [...this._tempInputs, ...this._distInputs, this._text, this._saveButton].forEach(el => {el.disabled = disabled;});
    }
    async _save() {
        if (this._busy || !window.MeshpointDisplayUnits.isLoaded() || window.meshpointReadOnly !== false) return;
        const next = {
            sidebar_custom_text: this._text.value,
            temperature: this._tempInputs.find(el => el.checked).value,
            distance: this._distInputs.find(el => el.checked).value,
        };
        this._busy = true;
        this._dirty = true;
        this._sync();
        const ok = await window.MeshpointDisplayUnits.savePrefs(next);
        if (ok) this._dirty = false;
        this._busy = false;
        this._sync();
        this._statusEl.dataset.kind = ok ? 'success' : 'error';
        this._statusEl.textContent = ok ? 'Saved on device. No restart required.' : 'Save failed. Settings were not confirmed. Try again.';
    }
}
window.MeshpointDisplayForm = MeshpointDisplayForm;
