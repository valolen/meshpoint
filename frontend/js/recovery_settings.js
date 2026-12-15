(() => {
"use strict";
const $=id=>document.getElementById("recovery-"+id);
let active=false, busy=false, request=null;
function syncToggles(){
    for(const id of ["lora","mqtt"]) $(id).closest("label").querySelector("span").textContent=$(id).checked?"On":"Off";
}
function setupRows(){
    for(let i=0;i<3;i++){
        const row=document.createElement("tr");row.className="ch-table__row";
        const idx=row.insertCell();idx.className="ch-table__idx";idx.textContent=i+1;
        for(const [suffix,caption,max] of [["name","Name",48],["id","Node ID",9],["key","Public Key (base64)",44]]){
            const input=document.createElement("input");input.id="recovery-"+suffix+"-"+i;
            input.className="ch-table__name-input";input.setAttribute("aria-label","Admin "+(i+1)+" "+caption);
            input.placeholder=suffix==="name"?"Optional name":suffix==="id"?"!xxxxxxxx":"Base64 public key";
            input.maxLength=max;input.autocomplete="off";input.spellcheck=false;row.insertCell().append(input);
        }
        $("admins").append(row);
    }
    for(const id of ["lora","mqtt"]) $(id).addEventListener("change",syncToggles);
}
async function load(){
    request?.abort();const current=new AbortController();request=current;
    $("fields").disabled=true;
    try{
        const res=await fetch("/api/config/recovery",{cache:"no-store",credentials:"same-origin",signal:current.signal});
        if(res.status===403){$("panel").hidden=true;return;}
        if(!res.ok)throw Error("HTTP "+res.status);
        const d=await res.json();if(current.signal.aborted)return;
        $("panel").hidden=false;
        const s=d.settings;
        $("identity").textContent="Local identity: "+(d.local_node_id||"Unavailable")+" · Meshtastic PKI: "+(d.pki_available?"Available":"Unavailable");
        $("lora").checked=s.lora_enabled;$("mqtt").checked=s.mqtt_enabled;syncToggles();
        $("lora").disabled=!d.dual_sync_available&&!s.lora_enabled;
        $("lora").closest("label").title=$("lora").disabled?"Requires Dual Sync mode":"";
        $("root").value=s.mqtt_topic_root;$("preferred").value=s.preferred_transport;
        for(let i=0;i<3;i++){
            $("name-"+i).value=s.administrators[i]?.name||"";
            $("id-"+i).value=s.administrators[i]?.node_id||"";
            $("key-"+i).value=s.administrators[i]?.public_key||"";
        }
        $("status").textContent=s.administrators.length+" / 3 administrators configured. "+(d.runtime_available?"LoRa PING / STATUS ready.":!d.dual_sync_available&&!s.lora_enabled?"LoRa Recovery requires Dual Sync mode.":d.runtime_reason||"Transport inactive.");
        $("target").disabled=$("command").disabled=$("send").disabled=!d.runtime_available;
        if (!$("target").value) $("target").value=s.administrators[0]?.node_id||"";
        $("fields").disabled=false;
    }catch(e){if(!current.signal.aborted){$("panel").hidden=false;$("status").textContent="Unable to load settings: "+e.message;}}
}
async function save(e){
    e.preventDefault();if(busy||!active)return;
    const administrators=[];
    for(let i=0;i<3;i++){
        const name=$("name-"+i).value.trim(),node_id=$("id-"+i).value.trim(),public_key=$("key-"+i).value.trim();
        if(!name&&!node_id&&!public_key)continue;
        if(!node_id||!public_key){$("status").textContent="Both Node ID and Public Key are required for each administrator.";return;}
        administrators.push({name,node_id,public_key});
    }
    const settings={lora_enabled:$("lora").checked,mqtt_enabled:$("mqtt").checked,if_chain:4,
        mqtt_topic_root:$("root").value.trim(),preferred_transport:$("preferred").value,administrators};
    busy=true;$("fields").disabled=true;
    try{
        const res=await fetch("/api/config/recovery",{method:"PUT",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(settings)});
        if(!res.ok){const d=await res.json().catch(()=>({}));throw Error(typeof d.detail==="string"?d.detail:"Invalid recovery settings (HTTP "+res.status+")");}
        await load();
        window.dispatchEvent(new Event("recovery-settings-saved"));
    }catch(e){$("status").textContent="Save failed: "+e.message;}
    finally{busy=false;if(active)$("fields").disabled=false;}
}
function formatStatus(s){
    const val=(v,unit="")=>v==null?"Unknown":v+unit;
    const metric=(v,digits,unit)=>v==null?"Unknown":Number(v).toFixed(digits)+unit;
    const duration=v=>v==null?"Unknown":Math.floor(v/86400)+"d "+Math.floor(v%86400/3600)+"h "+Math.floor(v%3600/60)+"m";
    return ["SYSTEM","Uptime: "+duration(s.uptime_seconds),(s.cpu_percent!==undefined?"CPU: "+val(s.cpu_percent,"%"):"CPU avg since boot: "+val(s.cpu_average_percent,"%")),"CPU temp: "+val(s.cpu_temperature_c," °C"),"RAM: "+val(s.ram_used_mib)+" / "+val(s.ram_total_mib," MiB"),"Disk: "+val(s.disk_used_mib)+" / "+val(s.disk_total_mib," MiB"),"","SERVICES","Meshpoint: "+s.meshpoint,"MP runtime uptime: "+duration(s.meshpoint_uptime_seconds),"LoRa: "+s.radio,"MQTT: "+s.mqtt,"","NETWORK","Interface: "+val(s.interface),"IPv4: "+val(s.ipv4),"Internet: "+s.internet,...(s.meshradar!==undefined?["MeshRadar: "+s.meshradar,"Gateway: "+val(s.gateway),"MAC: "+val(s.mac),"","RECOVERY","Remaining airtime: "+val(s.recovery_remaining_ms," ms"),"Request RSSI / SNR: "+metric(s.request_rssi,1," dBm")+" / "+metric(s.request_snr,2," dB"),"Response RSSI / SNR: "+metric(s.response_rssi,1," dBm")+" / "+metric(s.response_snr,2," dB")]:[]),...(s.total_nodes!==undefined?["","MESH NETWORK","Total nodes: "+val(s.total_nodes),"Active last 24h: "+val(s.active_nodes_24h),"Direct RF last 24h: "+val(s.direct_nodes_24h)]:[])].join("\n");
}
async function ping(){
    const command=$("command").value;
    $("send").disabled=true;$("result").textContent="Sending "+command.toUpperCase()+"…";
    try{
        const res=await fetch("/api/config/recovery/"+command,{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({node_id:$("target").value.trim()})});
        const d=await res.json();if(!res.ok)throw Error(typeof d.detail==="string"?d.detail:"HTTP "+res.status);
        $("result").textContent=d.response+" · LoRa · "+d.elapsed_ms+" ms"+(d.status?"\n\n"+formatStatus(d.status):"");
    }catch(e){$("result").textContent=e.message;}finally{if(active)await load();}
}
window.bindRecoverySettings=router=>{
    $("send").addEventListener("click",ping);
    window.addEventListener("hal-mode-refreshed",()=>{if(active&&!busy)load();});
    setupRows();$("form").addEventListener("submit",save);
    router.onRouteChange(route=>{active=route==="configuration/concentrator";if(active&&!busy)load();else request?.abort();});
};
})();
