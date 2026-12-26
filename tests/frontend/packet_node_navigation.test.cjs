const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const src = p => fs.readFileSync(path.join(__dirname,'../../frontend/js',p),'utf8');

function fixture() {
    const context=vm.createContext({window:{},document:{createElement:()=>({})}});
    vm.runInContext(src('node_cards.js')+'\n'+src('packet_detail_modal.js'),context);
    const cards=vm.runInContext('Object.create(NodeCards.prototype)',context);
    cards._localNodeId='eb3819c6';
    cards._nodes=[{node_id:'2b3c775f',long_name:'Remote',protocol:'meshtastic',has_position:false},
        {node_id:'272436dc',short_name:'Hop'}, {node_id:'mc:12345f',protocol:'meshcore'},
        {node_id:'eb3819c6',protocol:'meshtastic',long_name:'Old local'}];
    cards._localConfig={long_name:'Local AXON'};
    const modal=context.window.PacketDetailModal, events=[];
    modal.setNodeNavigation({resolve:(id,protocol)=>cards._findNavigationNode(id,protocol),open:node=>events.push(node)});
    modal.close=()=>events.push('close');
    return {context,cards,modal,events};
}

test('exact known From and To IDs open original drawer target, including local and no-position nodes',()=>{
    const {modal,events}=fixture();
    const rows=modal._meshRows({protocol:'meshtastic',source_id:'!2b3c775f',destination_id:'eb3819c6',relay_node:0x5f},id=>id,()=> 'Inferred');
    assert.equal(rows[0].nodeId,'!2b3c775f');
    assert.equal(rows[1].nodeId,'eb3819c6');
    assert.ok(!rows.find(r=>r.key==='Relay (inferred)').nodeId);
    const button=modal._row(rows[0].key,rows[0].val,undefined,rows[0].nodeId);
    assert.match(button.innerHTML, /<button[^>]+data-pdm-node-id="!2b3c775f"/);
    assert.equal(modal._navigateNode(rows[0].nodeId,'meshtastic'),true);
    assert.equal(events[0],'close');assert.equal(events[1].node_id,'2b3c775f');assert.equal(events[1].has_position,false);
    modal._navigateNode(rows[1].nodeId,'meshtastic');
    assert.equal(events[3].long_name,'Local AXON');
});
test('broadcast, unknown, short/relay IDs and wrong protocols cannot open nodes',()=>{
    const {modal,events,cards}=fixture();
    for(const id of ['ffffffff','ffff','00000000','unknown','775f','12345678',null]){
        assert.equal(modal._nodeLinkId(id,'meshtastic'),null);
        assert.equal(modal._navigateNode(id,'meshtastic'),false);
    }
    assert.equal(cards._findNavigationNode('mc:12345f','meshtastic'),null);
    assert.equal(cards._findNavigationNode('2b3c775f','meshcore'),null);
    assert.equal(cards._findNavigationNode('mc:12345f','meshcore').node_id,'mc:12345f');
    assert.equal(events.length,0);
    const rows=modal._meshRows({source_id:'2b3c775f',destination_id:'ffffffff'});
    assert.equal(rows[0].nodeId,'2b3c775f');assert.equal(rows[1].nodeId,undefined);
});
test('forward/return hop chips and request target link only exact known nodes; quote safety',()=>{
    const {modal}=fixture();
    const packet={source_id:'eb3819c6',destination_id:'2b3c775f',protocol:'meshtastic',decoded_payload:{request_id:42,route:['272436dc','ffffffff'],route_back:[0x272436dc],snr_towards:[0,0,0],snr_back:[0,0]}};
    const rows=modal._traceRows(packet,{formatNodeId:()=> 'Name" onclick="bad',shortNodeId:()=>'<hop>'});
    for(const r of rows.slice(0,2)){
        assert.match(r.html,/data-pdm-node-id="eb3819c6"/);
        assert.match(r.html,/data-pdm-node-id="2b3c775f"/);
        assert.match(r.html,/data-pdm-node-id="272436dc"/);
        assert.doesNotMatch(r.html,/data-pdm-node-id="ffffffff"/);
        assert.doesNotMatch(r.html,/ onclick="bad/);
        assert.match(r.html,/&lt;hop&gt;/);
    }
    delete packet.decoded_payload.request_id;
    assert.equal(modal._traceRows(packet,{})[1].nodeId,'2b3c775f');
});
test('all modal instances share navigation; map and packet use same drawer callback',()=>{
    const {context,events}=fixture();
    const modal=vm.runInContext('new PacketDetailModal()',context);
    modal.close=()=>events.push('history close');
    assert.equal(modal._navigateNode('2b3c775f','meshtastic'),true);
    assert.equal(events[0],'history close');
    const app=src('app.js');
    assert.match(app,/nodeMap\.setNodePopupActions\(\{[^]*?openNodeDrawer\(target\)/);
    assert.match(app,/const nodeNavigation = \{[^]*?open: openNodeDrawer/);
    assert.match(app,/PacketDetailModal\.setNodeNavigation\(nodeNavigation\)/);
    assert.match(app,/messagingPanel\?\.setNodeNavigation\(nodeNavigation\)/);
});
test('old asynchronous drawer details cannot replace a newly selected node',async()=>{
    const ctx=vm.createContext({window:{},document:{getElementById:()=>({classList:{add(){},remove(){}}})}});
    vm.runInContext(src('node_drawer.js'),ctx);
    const drawer=vm.runInContext('new NodeDrawer("test")',ctx), pending={};
    drawer._renderSkeleton=()=>{};
    drawer._renderFull=n=>{drawer.rendered=n.node_id;};
    drawer._fetchDetail=id=>new Promise(resolve=>{pending[id]=resolve;});
    drawer._fetchMetricsHistory=async()=>({});
    const first=drawer.open({node_id:'first'});const second=drawer.open({node_id:'second'});
    pending.second({});await second;
    pending.first({});await first;
    assert.equal(drawer.rendered,'second');
    const third=drawer.open({node_id:'third'});drawer.close();pending.third({});await third;
    assert.equal(drawer.rendered,'second');
});
