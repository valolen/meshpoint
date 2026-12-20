(() => {
"use strict";
const $=id=>document.getElementById("concentrator-"+id);
const mhz=n=>n==null?"—":(n/1e6).toFixed(4);
const lastRx=value=>{if(!value)return "Never";const date=new Date(value);return Number.isNaN(date.getTime())?"Unknown":date.toLocaleString();};
const hex=n=>n==null?"Unknown":"0x"+n.toString(16).toUpperCase().padStart(2,"0");
let diagnosticRequest=null, halRequest=null, currentRoute=null, switching=false, active=null, canSwitch=false;
const modeLabel=mode=>mode==="single"?"Single Sync":mode==="dual"?"Dual Sync":"Unknown";
const jobLabel={switching:"Restarting concentrator…",applied:"Mode changed successfully.",rolled_back:"Switch failed. Previous mode restored.",rollback_failed:"Switch and recovery failed. Check service logs.",rejected:"Mode change rejected.",unchanged:"Mode unchanged."};
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function showHal(d){
    active=d.active;
    canSwitch=d.switch_available && !d.recovery_lora && d.job?.state!=="switching";
    if(d.selected) $("hal-mode").value=d.selected;
    $("hal-active").textContent=modeLabel(active);
    $("hal-mode").disabled=switching||!canSwitch;
    $("hal-save").disabled=switching||!canSwitch||$("hal-mode").value===active;
    $("hal-result").textContent=[d.selected && d.selected!==active?"Selected: "+modeLabel(d.selected):"",d.recovery_lora?"Disable LoRa Recovery to change Sync Mode.":jobLabel[d.job?.state]||""].filter(Boolean).join(" · ");
}
async function switchHal(){
    const mode=$("hal-mode").value;
    if(switching||!canSwitch||mode===active||!window.confirm("Switch to "+modeLabel(mode)+" and restart Meshpoint?"))return;
    switching=true; $("hal-mode").disabled=true; $("hal-save").disabled=true;
    try{
        const r=await fetch("/api/concentrator/hal-mode?mode="+encodeURIComponent(mode),{method:"POST",credentials:"same-origin"});
        if(!r.ok){const d=await r.json();throw Error(d.detail||"HTTP "+r.status);}
        const result=await r.json();
        if(!result.scheduled)return;
        for(let i=0;i<150;i++){
            $("hal-result").textContent="Switching HAL; waiting for concentrator…";
            await wait(2000);
            let d;
            try{const r=await fetch("/api/concentrator/hal-variants",{cache:"no-store",credentials:"same-origin"});if(!r.ok)continue;d=await r.json();}catch(e){continue;}
            if(d.job?.requested!==mode)continue;
            if(["applied","rolled_back","rollback_failed","rejected","unchanged"].includes(d.job.state)) {showHal(d);return;}
        }
        throw Error("Switch outcome not confirmed; check journalctl -u meshpoint-hal-switch");
    }catch(e){switching=false;await refreshHal();$("hal-result").textContent=e.message;return;}
    finally{if(switching){switching=false;await refreshHal();}window.dispatchEvent(new Event("hal-mode-refreshed"));}
}
async function refreshDiagnostics(){
    diagnosticRequest?.abort();
    const current=new AbortController();diagnosticRequest=current;
    $("overview").textContent="Refreshing…";
    try {
        const response=await fetch("/api/concentrator/channels",{cache:"no-store",credentials:"same-origin",signal:current.signal});
        if(!response.ok)throw Error("HTTP "+response.status);
        const d=await response.json();
        if(current.signal.aborted)return;
        $("overview").textContent=d.started?`${(d.channels||[]).filter(ch=>ch.enabled).length} of 9 receivers active`:"Stopped";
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
                ch.enabled?hex(sync):"—",ch.enabled?(multi?(d.dual_sync?"LoRaWAN passive":"Multi-SF RX"):"Service modem"):"—",
                ch.enabled?(ch.packets??"—"):"—",ch.enabled?(ch.last_rx===undefined?"—":lastRx(ch.last_rx)):"—"]){
                row.insertCell().textContent=value;
            }
            rows.append(row);
        }
        $("rows").replaceChildren(rows);
    }catch(e){if(!current.signal.aborted){$("overview").textContent="Unavailable";$("status").textContent="Unable to load channels: "+e.message;$("rows").replaceChildren();$("summary").replaceChildren();}}
}
async function refreshHal(){
    halRequest?.abort();
    const current=new AbortController();halRequest=current;
    canSwitch=false;
    $("hal-mode").disabled=true;
    $("hal-save").disabled=true;
    for (const mode of ["single","dual"]) $("hal-"+mode).textContent="Unknown";
    try {
        const hal = await fetch("/api/concentrator/hal-variants", {cache:"no-store", credentials:"same-origin", signal:current.signal});
        if (!hal.ok) throw Error("HTTP "+hal.status);
        const data = await hal.json();
        if (current.signal.aborted) return;
        showHal(data);
        for (const mode of ["single","dual"]) {
            const variant = data.variants?.[mode];
            $("hal-"+mode).textContent = variant ? (variant.present?"Available":"Not available") : "Unknown";
        }
    } catch(e) { if (!current.signal.aborted) {canSwitch=false;$("hal-mode").disabled=true;$("hal-save").disabled=true;$("hal-active").textContent="Unknown";for (const mode of ["single","dual"]) $("hal-"+mode).textContent="Unavailable";} }
}
window.bindConcentratorDiagnostics=()=>{
    $("refresh").addEventListener("click",refreshDiagnostics);
};
window.refreshConcentratorDiagnostics=config=>{
    const root=document.getElementById("r-card-concentrator");
    if (!root || !config || currentRoute!=="radio") return;
    root.hidden=!!window.PlatformContext?.isNodePlatform(config);
    if(root.hidden){diagnosticRequest?.abort();return;}
    return refreshDiagnostics();
};
window.bindConcentratorChannels=router=>{
    $("hal-refresh").addEventListener("click",refreshHal);
    $("hal-mode").addEventListener("change",()=>{$("hal-save").disabled=switching||!canSwitch||$("hal-mode").value===active;});
    $("hal-save").addEventListener("click",switchHal);
    window.addEventListener("recovery-settings-saved",refreshHal);
    window.bindRecoverySettings?.(router);
    router.onRouteChange(route=>{
        currentRoute=route;
        if(route==="configuration/concentrator")refreshHal();
        else if(!switching)halRequest?.abort();
        if(route!=="radio")diagnosticRequest?.abort();
    });
};
})();
