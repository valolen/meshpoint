/** Server-owned node favorites. Browser memory is only a display cache. */
(function () {
    const CHANGE_EVENT = 'meshpoint:node-favorites';
    // Owner approved discarding the old local list, not importing it.
    try {
        localStorage.removeItem('meshpoint.nodeFavorites');
        localStorage.removeItem('meshpoint.nodeCards.favoritesOnly');
    } catch (_) {}

    let favorites = new Set();
    let loaded = false;
    let version = 0;
    let refreshSerial = 0;
    const pending = new Set();
    function emit() {
        window.dispatchEvent(new CustomEvent(CHANGE_EVENT, {
            detail: { list: [...favorites] },
        }));
    }

    class MeshpointNodeFavorites {
        static list() { return [...favorites]; }
        static has(nodeId) { return favorites.has(String(nodeId)); }
        static canEdit() { return loaded && window.meshpointReadOnly === false; }
        static async refresh() {
            const serial = ++refreshSerial;
            const startVersion = version;
            try {
                const res = await fetch('/api/nodes/favorites', {cache: 'no-store'});
                if (!res.ok) return false;
                const data = await res.json();
                if (!Array.isArray(data.favorites) || serial !== refreshSerial ||
                    startVersion !== version || pending.size) return false;
                const next = new Set(data.favorites.filter(id => typeof id === 'string'));
                const changed = !loaded || next.size !== favorites.size ||
                    [...next].some(id => !favorites.has(id));
                favorites = next;
                loaded = true;
                if (changed) emit();
                return true;
            } catch (_) { return false; }
        }
        static async toggle(nodeId) {
            const id = String(nodeId || '');
            if (!id || !this.canEdit() || pending.has(id)) return false;
            pending.add(id);
            version++;
            const enabled = !favorites.has(id);
            try {
                const res = await fetch('/api/nodes/' + encodeURIComponent(id) + '/favorite', {
                    method: 'PUT', headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({is_favorite: enabled}),
                });
                if (!res.ok) throw new Error('HTTP ' + res.status);
                const data = await res.json();
                if (data.node_id !== id || data.is_favorite !== enabled) {
                    throw new Error('Unexpected server response');
                }
                if (enabled) favorites.add(id);
                else favorites.delete(id);
                emit();
                return true;
            } catch (e) {
                window.alert('Favorite was not confirmed: ' + e.message);
                return false;
            } finally {
                pending.delete(id);
                version++;
            }
        }
        static onChange(handler) {
            window.addEventListener(CHANGE_EVENT, handler);
            return () => window.removeEventListener(CHANGE_EVENT, handler);
        }
    }
    window.MeshpointNodeFavorites = MeshpointNodeFavorites;
})();
