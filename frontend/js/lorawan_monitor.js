(() => {

"use strict";
const $=id=>document.getElementById("lorawan-"+id);
function td(row,value){const cell=row.insertCell();cell.textContent=value??"—";return cell;}
function num(value,digits){return value==null?"—":Number(value).toFixed(digits);}
let busy=false, active=false, auto=false, timer=null, controller=null;
async function refresh(){
 if(busy||!active)return;busy=true;
 const request=new AbortController();controller=request;
 try{
  const response=await fetch("/api/lorawan/frames?limit=100",{credentials:"same-origin",cache:"no-store",signal:request.signal});
  if(response.status===401){window.location.replace("/login?next=%2Florawan");return;}
  if(!response.ok)throw Error("HTTP "+response.status);
  const data=await response.json();if(request.signal.aborted)return;const cards=document.createDocumentFragment();
  for(const item of [{frame_type:"Total retained",count:data.counts.reduce((n,r)=>n+r.count,0)},...data.counts]){
   const card=document.createElement("div");card.className="card";const value=document.createElement("strong");value.textContent=item.count;card.append(value,document.createTextNode(item.frame_type));cards.append(card);
  }
  $("counts").replaceChildren(cards);
  const rows=document.createDocumentFragment();
  for(const frame of data.frames){
   const row=document.createElement("tr"),h=frame.header||{};
   td(row,new Date(frame.timestamp).toLocaleString());td(row,frame.frame_type);td(row,h.dev_addr||h.dev_eui);
   td(row,h.fcnt16);td(row,h.fport);td(row,frame.if_chain);td(row,num(frame.frequency_mhz,4));
   td(row,"SF"+frame.spreading_factor+" / "+frame.bandwidth_khz+" / "+(frame.coding_rate||"—"));
   td(row,num(frame.rssi,1));td(row,num(frame.snr,1));td(row,frame.size);
   const detail=document.createElement("details"),summary=document.createElement("summary"),code=document.createElement("code");
   summary.textContent="HEX";code.textContent=frame.raw_hex;detail.append(summary,code);row.insertCell().append(detail);rows.append(row);
  }
  $("rows").replaceChildren(rows);$("status").textContent=data.frames.length?"Updated "+new Date().toLocaleTimeString():"No passive frames captured yet.";
  try {
   const dr=await fetch("/api/lorawan/devices",{credentials:"same-origin",cache:"no-store",signal:request.signal});
   if(dr.status===401){window.location.replace("/login?next=%2Florawan");return;}
   if(!dr.ok)throw Error("HTTP "+dr.status);
   const devices=(await dr.json()).devices, list=document.createDocumentFragment();if(request.signal.aborted)return;
   for(const d of devices){
    const row=document.createElement("tr");
    td(row,d.kind);td(row,d.identifier);td(row,d.network?d.network+" / "+d.net_id:(d.kind==="DevAddr"?"Unknown":"—"));td(row,new Date(d.first_heard).toLocaleString());
    td(row,new Date(d.last_heard).toLocaleString());td(row,d.count);td(row,d.uplink);
    td(row,d.downlink);td(row,d.join);td(row,num(d.rssi,1));td(row,num(d.snr,1));
    td(row,d.frequencies.map(f=>num(f,4)).join(", "));td(row,d.ports.join(", ")||"—");list.append(row);
   }
   $("devices").replaceChildren(list);
   $("device-status").textContent=devices.length+" observed identifiers (not a unique device count)";
  }catch(e){if(request.signal.aborted)return;$("device-status").textContent="Unable to update devices: "+e.message;}
 }catch(e){if(request.signal.aborted)return;$("status").textContent="Unable to load frames: "+e.message;}
 finally{if(controller===request){busy=false;controller=null;}}
}
function setAuto(enabled){
 auto=enabled;
 $("auto").setAttribute("aria-pressed",String(auto));
 $("auto").textContent="Auto refresh: "+(auto?"ON":"OFF");
 if(timer!==null){clearInterval(timer);timer=null;}
 if(active&&auto)timer=setInterval(()=>{if(!document.hidden)refresh();},10000);
}
window.bindLoRaWANMonitor=function(router){
 $("refresh").addEventListener("click",refresh);
 $("auto").addEventListener("click",()=>{setAuto(!auto);if(auto)refresh();});
 router.onRouteChange(route=>{
  const next=route==="lorawan";
  if(next===active)return;
  active=next;
  if(active){setAuto(false);refresh();}
  else{setAuto(false);controller?.abort();controller=null;busy=false;}
 });
};

})();
