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
        for(const [suffix,caption,max] of [["id","Node ID",9],["key","Public Key (base64)",44]]){
            const input=document.createElement("input");input.id="recovery-"+suffix+"-"+i;
            input.className="ch-table__name-input";input.setAttribute("aria-label","Admin "+(i+1)+" "+caption);
            input.placeholder=suffix==="id"?"!xxxxxxxx":"Base64 public key";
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
        $("root").value=s.mqtt_topic_root;$("preferred").value=s.preferred_transport;
        for(let i=0;i<3;i++){
            $("id-"+i).value=s.administrators[i]?.node_id||"";
            $("key-"+i).value=s.administrators[i]?.public_key||"";
        }
        $("status").textContent=s.administrators.length+" / 3 administrators configured. "+(d.runtime_available?"LoRa PING ready.":d.runtime_reason||"Transport inactive.");
        $("target").disabled=$("send").disabled=!d.runtime_available;
        if (!$("target").value) $("target").value=s.administrators[0]?.node_id||"";
        $("fields").disabled=false;
    }catch(e){if(!current.signal.aborted){$("panel").hidden=false;$("status").textContent="Unable to load settings: "+e.message;}}
}
async function save(e){
    e.preventDefault();if(busy||!active)return;
    const administrators=[];
    for(let i=0;i<3;i++){
        const node_id=$("id-"+i).value.trim(),public_key=$("key-"+i).value.trim();
        if(!node_id&&!public_key)continue;
        if(!node_id||!public_key){$("status").textContent="Both Node ID and Public Key are required for each administrator.";return;}
        administrators.push({node_id,public_key});
    }
    const settings={lora_enabled:$("lora").checked,mqtt_enabled:$("mqtt").checked,if_chain:4,
        mqtt_topic_root:$("root").value.trim(),preferred_transport:$("preferred").value,administrators};
    busy=true;$("fields").disabled=true;
    try{
        const res=await fetch("/api/config/recovery",{method:"PUT",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(settings)});
        if(!res.ok){const d=await res.json().catch(()=>({}));throw Error(typeof d.detail==="string"?d.detail:"Invalid recovery settings (HTTP "+res.status+")");}
        await load();
    }catch(e){$("status").textContent="Save failed: "+e.message;}
    finally{busy=false;if(active)$("fields").disabled=false;}
}
async function ping(){
    $("send").disabled=true;$("result").textContent="Sending PING…";
    try{
        const res=await fetch("/api/config/recovery/ping",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({node_id:$("target").value.trim()})});
        const d=await res.json();if(!res.ok)throw Error(typeof d.detail==="string"?d.detail:"HTTP "+res.status);
        $("result").textContent=d.response+" · LoRa · "+d.elapsed_ms+" ms";
    }catch(e){$("result").textContent=e.message;}finally{if(active)await load();}
}
window.bindRecoverySettings=router=>{
    $("send").addEventListener("click",ping);
    setupRows();$("form").addEventListener("submit",save);
    router.onRouteChange(route=>{active=route==="configuration/concentrator";if(active&&!busy)load();else request?.abort();});
};
})();
