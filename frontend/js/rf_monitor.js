(() => {
"use strict";
const $ = id => document.getElementById("rfm-"+id);
const localTime = value => value ? new Date(value).toLocaleString() : "Never";
const mhz = n => (n/1e6).toFixed(4);
const rate = row => row.seconds > 0 ? (row.packets*3600/row.seconds).toFixed(1) : "—";
const elapsed = seconds => seconds >= 3600 ? (seconds/3600).toFixed(1)+" h" : seconds >= 60 ? (seconds/60).toFixed(1)+" min" : seconds.toFixed(1)+" s";
const sync = n => n==null ? "—" : "0x"+n.toString(16).toUpperCase().padStart(2,"0");
const busyStates = new Set(["scheduled","scanning"]);
const labels = {scheduled:"Scan scheduled",scanning:"Scan running",completed:"Scan completed; service reachable",failed:"Scan failed; Meshpoint restart requested",interrupted:"Scan interrupted; Meshpoint restart requested",restore_failed:"Restore failed; check SSH/service journal"};
let rows=[], visible=false, timer=null, controller=null, pending=null, canScan=false, launching=false;
function selectOptions(select, values, label){
    const previous=select.value;
    select.replaceChildren();
    const all=document.createElement("option");all.value="";all.textContent="All";select.append(all);
    for(const value of values){const option=document.createElement("option");option.value=String(value);option.textContent=label(value);select.append(option);}
    if(values.some(v=>String(v)===previous))select.value=previous;
}
function filtered(){
    return rows.filter(row=>(!$("mode").value||row.mode===$("mode").value)
        && (!$("frequency").value||String(row.frequency_hz)===$("frequency").value)
        && (!$("preset").value||(row.preset||"unlabelled")===$("preset").value));
}
function card(label,value){
    const node=document.createElement("div"), strong=document.createElement("strong");
    node.className="card";strong.textContent=value;node.append(strong,document.createTextNode(label));return node;
}
function render(){
    const list=filtered(), counts=new Map();
    let total=0, observed=0;
    for(const row of list){total+=row.packets;observed+=row.seconds||0;counts.set(row.frequency_hz,(counts.get(row.frequency_hz)||0)+row.packets);}
    $("summary").replaceChildren(card("CRC-valid packets",total),card("Observed frequencies",counts.size),card("Receiver time",elapsed(observed)));
    const chart=document.createDocumentFragment(), max=Math.max(1,...counts.values());
    for(const [freq,count] of [...counts.entries()].sort((a,b)=>a[0]-b[0])){
        const line=document.createElement("div"), name=document.createElement("span"), track=document.createElement("div"),
            fill=document.createElement("div"), value=document.createElement("span");
        line.className="rfm-bar-row";name.textContent=mhz(freq)+" MHz";
        track.className="rfm-bar-track";fill.className="rfm-bar-fill";fill.style.width=(100*count/max)+"%";
        value.textContent=count+" packets";track.append(fill);line.append(name,track,value);chart.append(line);
    }
    if(!list.length){const empty=document.createElement("div");empty.textContent="No observations for this filter.";chart.append(empty);}
    $("chart").replaceChildren(chart);
    const body=document.createDocumentFragment();
    for(const row of list){
        const tr=document.createElement("tr");
        for(const value of [row.mode==="scan"?"Scan":"Live","IF"+row.if_chain,mhz(row.frequency_hz),
            row.bandwidth_khz??"—",row.spreading_factor??"Multi",sync(row.sync_word),row.preset||"—",
            row.packets,elapsed(row.seconds||0),rate(row),row.strongest_rssi==null?"—":row.strongest_rssi.toFixed(1)+" dBm",localTime(row.last_rx)]){
            tr.insertCell().textContent=value;
        }body.append(tr);
    }
    $("rows").replaceChildren(body);
    $("export").disabled=!list.length;
}
function scanForm(){
    const frequencies=$("scan-frequencies").value.trim().split(/[\s,;]+/).filter(Boolean).map(Number);
    const presets=Array.from($("scan-form").querySelectorAll("input[name=rfm-scan-preset]:checked"), el=>el.value);
    const seconds=Number($("scan-seconds").value);
    const windows=new Set(frequencies).size*presets.length;
    const valid=frequencies.length>0&&frequencies.length<=20&&frequencies.every(f=>Number.isFinite(f)&&f>=863&&f<=870)
        && presets.length>0&&Number.isInteger(seconds)&&seconds>=10&&seconds<=900&&windows<=40&&windows*seconds<=7200;
    $("estimate").textContent=valid?windows+" windows · at least "+elapsed(windows*seconds):"Enter valid frequencies, presets and duration (maximum 40 windows / 2 hours).";
    $("start").disabled=!valid||!canScan||launching||!!pending||!!window.meshpointReadOnly;
    return valid?{frequencies,presets,seconds}:null;
}
function schedule(){
    clearTimeout(timer);
    if(visible)timer=setTimeout(refresh,pending?3500:15000);
}
async function refresh(){
    if(!visible)return;
    controller?.abort();
    const current=new AbortController();controller=current;
    try{
        const response=await fetch("/api/rf-monitor/history?hours="+encodeURIComponent($("hours").value),{cache:"no-store",credentials:"same-origin",signal:current.signal});
        if(!response.ok)throw Error("HTTP "+response.status);
        const data=await response.json();if(current.signal.aborted)return;
        rows=data.rows||[];
        selectOptions($("frequency"),[...new Set(rows.map(r=>r.frequency_hz))].sort((a,b)=>a-b),mhz);
        selectOptions($("preset"),[...new Set(rows.map(r=>r.preset||"unlabelled"))].sort(),v=>v==="unlabelled"?"Not labelled":v);
        render();
        $("status").textContent="Updated "+new Date().toLocaleTimeString();
        const job=data.job||{};
        const newer=pending && Date.parse(job.updated_at)>=pending.since-1500;
        let timedOut=false;
        if(newer && !busyStates.has(job.state))pending=null;
        else if(pending&&Date.now()>pending.until){pending=null;timedOut=true;$("job").textContent="Scan outcome not confirmed; check the service journal.";}
        else if(pending || busyStates.has(job.state)){
            $("job").textContent="Waiting for scan and Meshpoint restart…";
        }
        if(!pending&&!timedOut&&job.state)$("job").textContent=labels[job.state]||"Unknown scan state";
        canScan=!!data.scan_available&&!busyStates.has(job.state);
    }catch(error){
        if(current.signal.aborted)return;
        canScan=false;
        $("status").textContent=pending?"Waiting for Meshpoint to return…":"Unable to refresh history: "+error.message;
        if(pending&&Date.now()>pending.until){pending=null;$("job").textContent="Service did not return within the expected window; check SSH.";}
    }finally{
        if(controller===current){controller=null;scanForm();schedule();}
    }
}
async function start(event){
    event.preventDefault();
    const req=scanForm();
    if(!req||!canScan||launching||pending||window.meshpointReadOnly)return;
    if(!window.confirm("Pause Meshpoint and run a receive-only scan? The dashboard will disconnect until scanning completes."))return;
    launching=true;
    const since=Date.now(), windows=new Set(req.frequencies).size*req.presets.length;
    pending={since,until:since+(windows*(req.seconds+12)+120)*1000};
    $("job").textContent="Scheduling scan…";scanForm();
    try{
        const response=await fetch("/api/rf-monitor/scan",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify(req)});
        if(!response.ok){pending=null;const data=await response.json().catch(()=>({}));throw Error(typeof data.detail==="string"?data.detail:"HTTP "+response.status);}
        const result=await response.json();
        if(!result.scheduled){pending=null;throw Error("Scan was not scheduled");}
        $("job").textContent="Scan scheduled. Waiting for Meshpoint to return…";
    }catch(error){
        // The service may stop before the response reaches the browser.
        $("job").textContent=pending?"Response lost; waiting to confirm scan outcome…":error.message;
    }finally{launching=false;scanForm();schedule();}
}
function exportCsv(){
    const keys=["mode","if_chain","frequency_hz","bandwidth_khz","spreading_factor","sync_word","preset","packets","seconds","last_rx","strongest_rssi"];
    const quote=v=>'"'+String(v??"").replaceAll('"','""')+'"';
    const csv=[keys.join(","),...filtered().map(row=>keys.map(k=>quote(row[k])).join(","))].join("\n");
    const url=URL.createObjectURL(new Blob([csv],{type:"text/csv;charset=utf-8"}));
    const link=document.createElement("a");link.href=url;link.download="axon-rf-history.csv";link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
window.bindRFMonitor=router=>{
    $("refresh").addEventListener("click",refresh);
    $("export").addEventListener("click",exportCsv);
    $("hours").addEventListener("change",refresh);
    for(const id of ["mode","frequency","preset"])$(id).addEventListener("change",render);
    $("scan-form").addEventListener("input",scanForm);
    $("scan-form").addEventListener("submit",start);
    $("scan-form").hidden=!!window.meshpointReadOnly;
    router.onRouteChange(route=>{
        visible=route==="rf-monitor";
        if(visible){scanForm();refresh();}
        else{clearTimeout(timer);controller?.abort();controller=null;}
    });
};
})();
