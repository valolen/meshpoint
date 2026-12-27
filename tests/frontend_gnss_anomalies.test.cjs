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

test("GNSS page loads daily data, distinguishes comparable from missing, and clears failed reports", async () => {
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
            timezone:"UTC", origin_cells:[],
            days:[
                {date:"2020-01-01",positions:4,comparable:3,suspected:2},
                {date:"2020-01-02",positions:0,comparable:0,suspected:0}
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
    assert.equal(get("rows").children[0].children.length,5);
    assert.equal(get("rows").children[1].children.length,5);
    assert.match(get("status").textContent,/UTC/);
    assert.equal(get("rows").children[1].children[4].textContent,"—");
    fail=true;
    await get("refresh").events.click();
    assert.equal(get("rows").children.length,0);
    assert.equal(get("status").textContent,"Administrator access required.");
});

test("GNSS last-detected list labels previous reported regions and focuses map", async () => {
    const elements=new Map();
    const document={
        getElementById(id) {
            if(!elements.has(id)) elements.set(id,new Element());
            return elements.get(id);
        },
        createElement(){return new Element();}
    };
    const rectangles=[], fits=[], popups=[];
    let opened=0;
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
        rectangle(bounds){rectangles.push(bounds);return {bindTooltip(){return this;},bindPopup(content){popups.push(content);return this;},openPopup(){opened++;},addTo(){return this;}};}
    };
    const window={L,createMapTileLayer(m){assert.equal(m,map);usedSharedTiles=true;}};
    const fetch=async()=>({ok:true,json:async()=>({
        timezone:"UTC",cell_center_max_km:10,min_cell_nodes:2,
        origin_cells:[{south:40,west:10,north:40.1,east:10.13,observations:3,distinct_sources:2,
            daily_observations:[{date:"2020-01-02",observations:2}],daily_withheld:1}],
        recent_cells:[{south:40,west:10,north:40.1,east:10.13,observations:3,last_detected:"2020-01-02",place:{city:"Example City",country:"Example Country",distance_km:4}}],
        days:[{date:"2020-01-02",positions:10,comparable:9,suspected:6}]
    })});
    const code=fs.readFileSync(path.join(__dirname,"../frontend/js/gnss_anomalies.js"),"utf8");
    vm.runInNewContext(code,{window,L,document,fetch,encodeURIComponent});
    window.bindGNSSAnomalies({onRouteChange(fn){fn("gnss-anomalies");}});
    await new Promise(setImmediate);
    assert.equal(usedSharedTiles,true);
    assert.equal(JSON.stringify(rectangles),JSON.stringify([[[40,10],[40.1,10.13]]]));
    assert.equal(fits.length,1);
    const row=document.getElementById("gnss-recent").children[0];
    assert.equal(row.children[0].textContent,"Example Country · Example City");
    assert.match(row.children[1].textContent,/2020-01-02 UTC · 3 obs/);
    row.events.click();
    assert.equal(fits.length,2);
    assert.equal(opened,1);
    assert.equal(popups.length,1);
    const content=popups[0];
    assert.equal(content.children[0].textContent,"Example Country · Example City");
    assert.equal(content.children[1].children[1].textContent,"3");
    assert.equal(content.children[1].children[3].textContent,"2");
    assert.equal(content.children[1].children[5].textContent,"50.0%");
    assert.equal(content.children[3].children[0].children[0].textContent,"2020-01-02");
    assert.match(content.children[4].textContent,/1 observations not shown/);
    assert.equal(JSON.stringify(fits[1]),JSON.stringify([[40,10],[40.1,10.13]]));
    assert.match(document.getElementById("gnss-map-status").textContent,/Previous reported regions/);
    assert.match(document.getElementById("gnss-map-status").textContent,/within 10 km/);
});
