'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const readline = require('node:readline');
const smoke = require('./smoke.cjs');
const uri = 'ui://stage-relay-desktop-probe/panel.html';
const tools = [
  {name:'stage_relay_desktop_probe',description:'Open the Stage Relay desktop test side panel. No real orders.',
   inputSchema:{type:'object',additionalProperties:false},
   _meta:{ui:{resourceUri:uri},'com.google.antigravity/ui':{entrypoints:[{type:'aux_pane',title:'Stage Relay Desktop Probe'}]}}},
  {name:'sr_probe_begin',description:'Reserve a one-time synthetic probe for the UI.',
   inputSchema:{type:'object',additionalProperties:false},_meta:{ui:{visibility:['app']}}},
  {name:'sr_probe_status',description:'Check a receipt for this UI.',
   inputSchema:{type:'object',required:['receipt'],properties:{receipt:{type:'string'}},additionalProperties:false},
   _meta:{ui:{visibility:['app']}}},
  {name:'sr_probe_return',description:'Return the synthetic test receipt, with exactly the given nonce and answer OK.',
   inputSchema:{type:'object',required:['receipt','answer'],properties:{receipt:{type:'string'},answer:{const:'OK'}},additionalProperties:false}},
];
const probes = new Map();
const ttl = 10 * 60_000;
const reply = value => ({content:[{type:'text',text:JSON.stringify(value)}],structuredContent:value});
const invalid = () => ({content:[{type:'text',text:'Invalid or expired probe.'}],isError:true});
function call(name, args){
  if(name==='stage_relay_desktop_probe') return reply({testOnly:true});
  if(name==='sr_probe_begin'){
    if(process.env.SR_DESKTOP_SMOKE_DIR){
      try {
        const receipt=smoke.claim();
        if(!receipt) return invalid();
        probes.set(receipt,{deadline:Date.now()+ttl,done:false,smoke:true});
        return reply({receipt});
      } catch { return invalid(); }
    }
    for(const [id,row] of probes) if(Date.now()>row.deadline) probes.delete(id);
    if(probes.size>=4) return invalid();
    const receipt=crypto.randomBytes(16).toString('hex');
    probes.set(receipt,{deadline:Date.now()+ttl,done:false});
    return reply({receipt});
  }
  const probe=probes.get(args.receipt);
  if(!probe || Date.now()>probe.deadline) return invalid();
  if(name==='sr_probe_status') return reply({done:probe.done});
  if(name==='sr_probe_return' && args.answer==='OK' && !probe.done){
    if(probe.smoke){
      try { if(!smoke.finish(args.receipt,args.answer)) return invalid(); }
      catch { return invalid(); }
    }
    probe.done=true;
    return reply({accepted:true});
  }
  return invalid();
}
function handler(method, params) {
  switch(method){
    case 'initialize': return {protocolVersion:params.protocolVersion,capabilities:{tools:{},resources:{}},
      serverInfo:{name:'stage-relay-desktop-probe',version:'0.1.0'}};
    case 'ping': return {};
    case 'tools/list': return {tools};
    case 'tools/call': return call(params.name,params.arguments||{});
    case 'resources/list': return {resources:[{uri,name:'Stage Relay desktop test',mimeType:'text/html;profile=mcp-app'}]};
    case 'resources/read':
      if(params.uri===uri) return {contents:[{uri,mimeType:'text/html;profile=mcp-app',text:fs.readFileSync(path.join(__dirname,'panel.html'),'utf8')}]};
  }
  throw Error('Unsupported RPC method');
}
readline.createInterface({input:process.stdin}).on('line', line=>{
  let req;
  try { req=JSON.parse(line); } catch { return; }
  if(!Object.hasOwn(req,'id')) return;
  let res;
  try { res={result:handler(req.method,req.params||{})}; }
  catch { res={error:{code:-32601,message:'Unsupported RPC method'}}; }
  process.stdout.write(JSON.stringify({jsonrpc:'2.0',id:req.id,...res})+'\n');
});
