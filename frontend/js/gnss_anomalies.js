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
    const rectangles = new Map();
    const cellKey = c => JSON.stringify([c.south,c.west,c.north,c.east]);
    function regionDetails(c, place, total) {
        const content = make("div",null,"gnss-region-details");
        content.append(make("strong",place ? place.country+" · "+place.city : "Previous reported region",
            "gnss-region-title"));
        const stats = make("dl",null,"gnss-region-stats");
        for (const [label,value] of [
            ["Anomalous observations",c.observations],
            ["Distinct sources",c.distinct_sources ?? "—"],
            ["Share of all suspected",total ? (100*c.observations/total).toFixed(1)+"%" : "—"]
        ]) stats.append(make("dt",label),make("dd",String(value)));
        content.append(stats,make("strong","Daily history (UTC)"));
        const daily = make("div",null,"gnss-region-days");
        for(const d of c.daily_observations || []) {
            const row = make("div",null,"gnss-region-day");
            row.append(make("span",d.date),make("strong",String(d.observations)));
            daily.append(row);
        }
        if(!daily.children.length) daily.append(make("span","No qualifying daily breakdown."));
        content.append(daily);
        if(c.daily_withheld) content.append(make("div",
            c.daily_withheld+" observations not shown by day (source threshold).","gnss-region-note"));
        content.append(make("div","Historical aggregate; not verified device locations.","gnss-region-note"));
        return content;
    }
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
        rectangles.clear();
        const places = new Map((report.recent_cells || []).map(c=>[cellKey(c),c.place]));
        const total = report.days.reduce((n,d)=>n+d.suspected,0);
        const allBounds = [];
        for (const c of report.origin_cells || []) {
            const bounds = [[c.south,c.west],[c.north,c.east]];
            if (!bounds.flat().every(Number.isFinite)) continue;
            allBounds.push(...bounds);
            const rect = L.rectangle(bounds,{color:"#16a9c4",weight:1,fillOpacity:0.35})
                .bindTooltip(String(c.observations)+" anomalous observations")
                .bindPopup(regionDetails(c,places.get(cellKey(c)),total),{maxWidth:300})
                .addTo(cells);
            rectangles.set(cellKey(c),rect);
        }
        map.invalidateSize();
        const signature = JSON.stringify(allBounds);
        if (allBounds.length && signature !== fittedCells) {
            map.fitBounds(allBounds,{maxZoom:9,padding:[20,20]});
        }
        fittedCells = signature;
        const summary = allBounds.length
            ? `Previous reported regions · ≥${report.min_cell_nodes} distinct sources per cell · center within ${report.cell_center_max_km} km.`
            : `No previous regions with at least ${report.min_cell_nodes} distinct sources.`;
        $("map-status").textContent = summary + ` Unknown origin: ${report.unknown_origin ?? 0} · Below map threshold: ${report.below_map_threshold ?? 0}.`;
    }
    function renderRecent(report) {
        const list = $("recent");
        list.replaceChildren();
        for (const c of report.recent_cells || []) {
            const bounds = [[c.south,c.west],[c.north,c.east]];
            const button = make("button",null,"gnss-recent-row");
            button.type = "button";
            const place = c.place;
            const title = place ? place.country + " · " + place.city : "Unknown region";
            button.append(
                make("strong",title,"gnss-recent-place"),
                make("span",c.last_detected + " UTC · " + c.observations + " obs.","gnss-recent-meta"),
                make("span",place ? "Nearest listed place · ~"+place.distance_km+" km" : "Local place catalog unavailable","gnss-recent-meta")
            );
            button.disabled = !map || !bounds.flat().every(Number.isFinite);
            button.addEventListener("click",()=>{
                if(map) {
                    map.fitBounds(bounds,{maxZoom:9,padding:[20,20]});
                    rectangles.get(cellKey(c))?.openPopup();
                }
            });
            list.append(button);
        }
        if(!list.children.length) list.append(make("p","No qualifying previous regions in this period.","gnss-recent-empty"));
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
        for(const d of days) {
            const pct = rate(d.suspected,d.comparable);
            const tr = make("tr");
            for(const value of [d.date,d.positions,d.comparable,d.suspected,pct])
                tr.append(make("td",String(value)));
            $("rows").append(tr);
        }
        renderMap(report);
        renderRecent(report);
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
            $("recent").replaceChildren();
            if(cells) cells.clearLayers();
            rectangles.clear();
            $("map-status").textContent="";
            $("status").textContent=error.message;
        }
    }
    window.bindGNSSAnomalies = router => {
        if(!$("refresh")) return;
        $("refresh").addEventListener("click",load);
        $("days").addEventListener("change",load);
        router.onRouteChange(route=>{if(route==="gnss-anomalies") load();});
    };
})();
