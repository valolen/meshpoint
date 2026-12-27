(() => {
    "use strict";
    const $ = id => document.getElementById("gnss-" + id);
    const make = (tag, text, cls) => {
        const el = document.createElement(tag);
        if (text != null) el.textContent = text;
        if (cls) el.className = cls;
        return el;
    };
    let request = 0, map = null, cells = null, fittedCells = null;
    function renderMap(report) {
        if (!window.L) {
            $("map-status").textContent = "Map unavailable.";
            return;
        }
        if (!map) {
            map = L.map($("map"), {worldCopyJump:true}).setView([15,0],2);
            if (window.createMapTileLayer) window.createMapTileLayer(map);
            else L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                {attribution:"© OpenStreetMap contributors",maxZoom:12}).addTo(map);
            cells = L.layerGroup().addTo(map);
        }
        cells.clearLayers();
        const allBounds = [];
        for (const c of report.reported_cells) {
            const bounds = [[c.south,c.west],[c.north,c.east]];
            if (!bounds.flat().every(Number.isFinite)) continue;
            allBounds.push(...bounds);
            L.rectangle(bounds,{color:"#16a9c4",weight:1,fillOpacity:0.35})
                .bindTooltip(String(c.observations)+" anomalous observations").addTo(cells);
        }
        map.invalidateSize();
        const signature = JSON.stringify(allBounds);
        if (allBounds.length && signature !== fittedCells) {
            map.fitBounds(allBounds,{maxZoom:9,padding:[20,20]});
        }
        fittedCells = signature;
        $("map-status").textContent = allBounds.length
            ? `Cell centers within ${report.cell_center_max_km} km of reported coordinates; minimum ${report.min_cell_nodes} distinct sources per cell.`
            : `No reported cells with at least ${report.min_cell_nodes} distinct sources.`;
    }
    async function importArchive() {
        const file=$("archive").files[0];
        if(!file || file.size>256000) {
            $("import-status").textContent="Choose a CSV file (up to 256 kB).";
            return;
        }
        $("import").disabled=true;
        try {
            const response=await fetch("/api/gnss-anomalies/alert-archive",{
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({csv:await file.text()})
            });
            const data=await response.json();
            if(!response.ok) throw new Error(typeof data.detail==="string"?data.detail:"Import failed.");
            $("import-status").textContent="Imported "+data.imported_days+" historical days.";
            $("archive").value="";
            await load();
        } catch(error) {
            $("import-status").textContent=error.message;
        } finally { $("import").disabled=false; }
    }
    function render(report) {
        const days = report.days;
        const sum = key => days.reduce((n, d) => n + d[key], 0);
        const comparable = sum("comparable"), suspects = sum("suspected");
        const rate = (n,d) => d ? (100*n/d).toFixed(1)+"%" : "—";
        $("summary").replaceChildren();
        for(const [label,value] of [["Positions",sum("positions")],["Comparable",comparable],
            ["Suspected anomalies",suspects],["Anomaly share",rate(suspects,comparable)]]) {
            const card = make("div",null,"stat-card");
            card.append(make("div",label,"stat-card__label"),make("div",String(value),"stat-card__value"));
            $("summary").append(card);
        }
        $("rows").replaceChildren();
        $("chart").replaceChildren();
        for(const d of days) {
            const pct = rate(d.suspected,d.comparable);
            const tr = make("tr");
            const alert = d.alert_seconds == null ? "—" : Math.floor(d.alert_seconds/3600)+" h "+Math.floor(d.alert_seconds%3600/60)+" min";
            for(const value of [d.date,d.positions,d.comparable,d.suspected,pct,alert])
                tr.append(make("td",String(value)));
            $("rows").append(tr);
            const line = make("div",null,"rfm-bar-row");
            const track = make("div",null,"rfm-bar-track");
            const bar = make("div",null,"rfm-bar-fill");
            bar.style.width = (d.comparable ? 100*d.suspected/d.comparable : 0)+"%";
            track.append(bar);
            line.append(make("span",d.date),track,make("span",pct));
            $("chart").append(line);
        }
        renderMap(report);
        $("status").textContent = "Completed days · "+report.timezone+" · latest day omitted";
    }
    async function load() {
        const seq=++request;
        $("status").textContent = "Loading historical observations…";
        try {
            const response=await fetch("/api/gnss-anomalies/history?days="+encodeURIComponent($("days").value));
            if(!response.ok) throw new Error(response.status===403 ? "Administrator access required." :
                response.status===422 ? "Choose a shorter period." : "History unavailable.");
            const report=await response.json();
            if(seq===request) render(report);
        } catch(error) {
            if(seq!==request) return;
            $("summary").replaceChildren();
            $("rows").replaceChildren();
            $("chart").replaceChildren();
            if(cells) cells.clearLayers();
            $("map-status").textContent="";
            $("status").textContent=error.message;
        }
    }
    window.bindGNSSAnomalies = router => {
        if(!$("refresh")) return;
        $("refresh").addEventListener("click",load);
        $("days").addEventListener("change",load);
        $("import").addEventListener("click",importArchive);
        router.onRouteChange(route=>{if(route==="gnss-anomalies") load();});
    };
})();
