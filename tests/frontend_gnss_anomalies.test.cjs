const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

class Element {
    constructor() { this.children=[]; this.events={}; this.style={}; this.value="7"; this.textContent=""; }
    append(...items) { this.children.push(...items); }
    replaceChildren(...items) { this.children=items; }
    addEventListener(name,fn) { this.events[name]=fn; }
}

test("GNSS page loads daily data, distinguishes no alert from missing, and clears failed reports", async () => {
    const elements = new Map();
    const document={
        getElementById(id) {
            if(!elements.has(id)) elements.set(id,new Element());
            return elements.get(id);
        },
        createElement() {return new Element();}
    };
    const get=id=>document.getElementById("gnss-"+id);
    let routeChange, fail=false;
    const calls=[];
    const window={};
    const fetch=async url=>{
        calls.push(url);
        if(fail) return {ok:false,status:403};
        return {ok:true,json:async()=>({
            timezone:"Europe/Kyiv", reported_cells:[],
            days:[
                {date:"2020-01-01",positions:4,comparable:3,suspected:2,alert_seconds:0},
                {date:"2020-01-02",positions:0,comparable:0,suspected:0,alert_seconds:null}
            ]
        })};
    };
    const code=fs.readFileSync(path.join(__dirname,"../frontend/js/gnss_anomalies.js"),"utf8");
    vm.runInNewContext(code,{window,document,fetch,encodeURIComponent});
    window.bindGNSSAnomalies({onRouteChange(fn){routeChange=fn;}});
    routeChange("dashboard");
    assert.equal(calls.length,0);
    routeChange("gnss-anomalies");
    await new Promise(setImmediate);
    assert.equal(calls[0],"/api/gnss-anomalies/history?days=7");
    assert.equal(get("summary").children[3].children[1].textContent,"66.7%");
    assert.equal(get("rows").children[0].children[5].textContent,"0 h 0 min");
    assert.equal(get("rows").children[1].children[5].textContent,"—");
    assert.equal(get("rows").children[1].children[4].textContent,"—");
    fail=true;
    await get("refresh").events.click();
    assert.equal(get("rows").children.length,0);
    assert.equal(get("status").textContent,"Administrator access required.");
});

test("GNSS map uses per-cell geographic bounds and shared map tiles", async () => {
    const elements=new Map();
    const document={
        getElementById(id) {
            if(!elements.has(id)) elements.set(id,new Element());
            return elements.get(id);
        },
        createElement(){return new Element();}
    };
    const rectangles=[], fits=[];
    let usedSharedTiles=false;
    const map={
        setView(){return this;},
        invalidateSize(){},
        fitBounds(bounds){fits.push(bounds);}
    };
    const layer={addTo(){return this;},clearLayers(){}};
    const L={
        map(){return map;},
        layerGroup(){return layer;},
        rectangle(bounds){rectangles.push(bounds);return {bindTooltip(){return this;},addTo(){return this;}};}
    };
    const window={L,createMapTileLayer(m){assert.equal(m,map);usedSharedTiles=true;}};
    const fetch=async()=>({ok:true,json:async()=>({
        timezone:"Europe/Kyiv",cell_center_max_km:10,min_cell_nodes:2,
        reported_cells:[{south:40,west:10,north:40.1,east:10.13,observations:3}],
        days:[]
    })});
    const code=fs.readFileSync(path.join(__dirname,"../frontend/js/gnss_anomalies.js"),"utf8");
    vm.runInNewContext(code,{window,L,document,fetch,encodeURIComponent});
    window.bindGNSSAnomalies({onRouteChange(fn){fn("gnss-anomalies");}});
    await new Promise(setImmediate);
    assert.equal(usedSharedTiles,true);
    assert.equal(JSON.stringify(rectangles),JSON.stringify([[[40,10],[40.1,10.13]]]));
    assert.equal(fits.length,1);
    assert.match(document.getElementById("gnss-map-status").textContent,/within 10 km/);
});
