(() => {
"use strict";
const $=id=>document.getElementById("concentrator-"+id);
const mhz=n=>n==null?"—":(n/1e6).toFixed(4);
const hex=n=>n==null?"Unknown":"0x"+n.toString(16).toUpperCase().padStart(2,"0");
let request=null;
async function refresh(){
    request?.abort();
    const current=new AbortController();request=current;
    for (const mode of ["single","dual"]) $("hal-"+mode).textContent="Unknown";
    try {
        const response=await fetch("/api/concentrator/channels",{cache:"no-store",credentials:"same-origin",signal:current.signal});
        if(!response.ok)throw Error("HTTP "+response.status);
        const d=await response.json();
        if(current.signal.aborted)return;
        $("status").textContent=d.started?"Concentrator running":"Concentrator not running";
        const cards=document.createDocumentFragment();
        for(const [label,value] of [
            ["RF0 center",mhz(d.rf_centers_hz?.[0])+" MHz"],
            ["RF1 center",mhz(d.rf_centers_hz?.[1])+" MHz"],
            ["Dual Sync",d.dual_sync==null?"Unknown":d.dual_sync?"ON":"OFF"],
            ["Multichannel RX",d.multichannel_rx==null?"Unknown":d.multichannel_rx?"ON":"OFF"],
            ["RF0 offset",d.rf0_offset_hz==null?"—":d.rf0_offset_hz/1000+" kHz"],
            ["Multi-SF mask",d.multisf_mask==null?"HAL default":hex(d.multisf_mask)],
            ["Multi-SF preamble",d.multisf_preamble??"HAL default"],
            ["Service preamble",d.service_preamble??"—"]
        ]){
            const card=document.createElement("div");card.className="card";
            const strong=document.createElement("strong");strong.textContent=value;
            card.append(strong,document.createTextNode(label));cards.append(card);
        }
        $("summary").replaceChildren(cards);
        const rows=document.createDocumentFragment();
        for(const ch of d.channels||[]){
            const row=document.createElement("tr"), multi=ch.if_chain<8;
            const sync=multi&&d.dual_sync?0x34:d.service_syncword;
            for(const value of ["IF"+ch.if_chain,ch.enabled?"Enabled":"Disabled",mhz(ch.frequency_hz),
                ch.rf_chain==null?"—":"RF"+ch.rf_chain,ch.if_offset_hz==null?"—":ch.if_offset_hz/1000,
                ch.bandwidth_khz??"—",ch.enabled?(multi?"Multi-SF":"SF"+ch.spreading_factor):"—",
                ch.enabled?hex(sync):"—",ch.enabled?(multi?(d.dual_sync?"LoRaWAN passive":"Multi-SF RX"):"Service modem"):"—"]){
                row.insertCell().textContent=value;
            }
            rows.append(row);
        }
        $("rows").replaceChildren(rows);
        try {
            const hal = await fetch("/api/concentrator/hal-variants", {cache:"no-store", credentials:"same-origin", signal:current.signal});
            if (!hal.ok) throw Error("HTTP "+hal.status);
            const {variants} = await hal.json();
            if (current.signal.aborted) return;
            for (const mode of ["single","dual"]) {
                const variant = variants?.[mode];
                $("hal-"+mode).textContent = variant ? variant.library+" — "+(variant.present?"Present":"Not installed") : "Unknown";
            }
        } catch(e) { if (!current.signal.aborted) for (const mode of ["single","dual"]) $("hal-"+mode).textContent="Unavailable"; }
    }catch(e){if(!current.signal.aborted){$("status").textContent="Unable to load channels: "+e.message;$("rows").replaceChildren();$("summary").replaceChildren();}}
}
window.bindConcentratorChannels=router=>{
    $("refresh").addEventListener("click",refresh);
    window.bindRecoverySettings?.(router);
    router.onRouteChange(route=>{if(route==="configuration/concentrator")refresh();else request?.abort();});
};
})();
