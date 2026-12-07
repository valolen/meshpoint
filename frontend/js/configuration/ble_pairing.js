/* BLE pairing is visible only to a currently authorized admin. */
(() => {
    let modal, pendingKey = '', busy = false, card;
    async function api(path, method = 'GET') {
        const res = await fetch('/api/ble/' + path, {method, credentials: 'same-origin', cache: 'no-store'});
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res.json();
    }
    function close() {
        if (modal) modal.close();
        pendingKey = '';
    }
    function popup(pending) {
        if (!pending) { close(); return; }
        const key = pending.device + ':' + pending.pin + ':' + pending.confirm;
        if (key === pendingKey && modal?.open) return;
        pendingKey = key;
        if (!modal) {
            modal = document.createElement('dialog');
            modal.style.cssText = 'background:#202630;color:#fff;border:1px solid #78808c;border-radius:12px;padding:24px;position:fixed;inset:0;margin:auto;width:min(420px,calc(100vw - 32px));height:fit-content;max-height:calc(100dvh - 32px);overflow:auto;box-sizing:border-box;text-align:center';
            modal.innerHTML = '<h2>Bluetooth pairing</h2><p data-peer></p><h1 data-pin></h1><p data-help></p><button data-confirm>Confirm matching PIN</button> <button data-cancel>Cancel</button>';
            document.body.append(modal);
            modal.addEventListener('cancel', e => {e.preventDefault(); action('cancel');});
            modal.querySelector('[data-confirm]').onclick = () => action('confirm');
            modal.querySelector('[data-cancel]').onclick = () => action('cancel');
        }
        modal.querySelector('[data-peer]').textContent = pending.device.replace(/^dev_/, '').replaceAll('_', ':');
        modal.querySelector('[data-pin]').textContent = pending.pin;
        modal.querySelector('[data-help]').textContent = pending.confirm ? 'Check that both PINs match. Confirm on your phone first, then immediately confirm here.' : 'Enter this PIN on your phone.';
        modal.querySelector('[data-confirm]').hidden = !pending.confirm;
        if (!modal.open) modal.showModal();
    }
    async function action(path) {
        try { await api(path, 'POST'); if (path !== 'pair') close(); }
        catch (e) { alert('Bluetooth: ' + e.message); }
        await poll();
    }
    async function poll() {
        if (busy) return;
        busy = true;
        try {
            const state = await api('status');
            const host = document.getElementById('cfg-radio-panel');
            if (host && !host.classList.contains('section__placeholder') && (!card || !card.isConnected)) card = null;
            if (host && (!card || !card.isConnected) && host.querySelector('.cfg-section')) {
                card = document.createElement('div');
                card.style.cssText = 'padding:16px;border:1px solid #667080;border-radius:8px;margin:12px 0';
                card.innerHTML = '<h3>Bluetooth</h3><p>Pairing mode: Random PIN</p><p data-status></p><button data-pair>Enable pairing (120 s)</button> <button data-stop>Cancel pairing</button>';
                host.querySelector('.cfg-section').append(card);
                card.querySelector('[data-pair]').onclick = () => action('pair');
                card.querySelector('[data-stop]').onclick = () => action('cancel');
            }
            if (card) card.querySelector('[data-status]').textContent = (state.pairable ? 'Pairing enabled' : 'Pairing closed') + (state.tx_enabled ? ' · TX enabled' : ' · RX only');
            popup(state.pending);
        } catch (_) { close(); if (card) {card.remove(); card = null;} }
        finally { busy = false; }
    }
    setInterval(poll, 1500);
    poll();
})();
