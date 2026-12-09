(() => {
"use strict";
const $=id=>document.getElementById("recovery-"+id);
let active=false, busy=false, request=null;
function setupRows(){
    for(let i=0;i<3;i++){
        const row=document.createElement("div");row.className="recovery-admin";
        for(const [suffix,caption,max] of [["id","Admin "+(i+1)+" Node ID",9],["key","Public Key (base64)",44]]){
            const label=document.createElement("label");label.textContent=caption;
            const input=document.createElement("input");input.id="recovery-"+suffix+"-"+i;
            input.maxLength=max;input.autocomplete="off";input.spellcheck=false;label.append(input);row.append(label);
        }
        $("admins").append(row);
    }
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
        $("lora").checked=s.lora_enabled;$("mqtt").checked=s.mqtt_enabled;
        $("root").value=s.mqtt_topic_root;$("preferred").value=s.preferred_transport;
        for(let i=0;i<3;i++){
            $("id-"+i).value=s.administrators[i]?.node_id||"";
            $("key-"+i).value=s.administrators[i]?.public_key||"";
        }
        $("status").textContent=s.administrators.length+" / 3 administrators configured. Transport inactive.";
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
        $("status").textContent="Saved. Transport remains inactive.";
    }catch(e){$("status").textContent="Save failed: "+e.message;}
    finally{busy=false;if(active)$("fields").disabled=false;}
}
window.bindRecoverySettings=router=>{
    setupRows();$("form").addEventListener("submit",save);
    router.onRouteChange(route=>{active=route==="concentrator-channels";if(active&&!busy)load();else request?.abort();});
};
})();
