'use strict';
const fs=require('node:fs'), path=require('node:path'), crypto=require('node:crypto');
const readline=require('node:readline');
try{
 const c=JSON.parse(fs.readFileSync(path.join(__dirname,'pairing.local.json'),'utf8'));
 for(const name of ['STAGE_RELAY_DESKTOP_SPOOL','STAGE_RELAY_DESKTOP_KEY','STAGE_RELAY_DESKTOP_PROJECT_ROOT']){
   if(!process.env[name]&&typeof c[name]==='string')process.env[name]=c[name];
 }
}catch{}
const dir=process.env.STAGE_RELAY_DESKTOP_SPOOL;
const secret=process.env.STAGE_RELAY_DESKTOP_KEY||'';
const secretPattern=/^[0-9a-f]{64}$/;
const ticketPattern=/^[0-9a-f]{32}$/;
const uri='ui://sr-private-desktop/panel.html';
const project=process.env.STAGE_RELAY_DESKTOP_PROJECT_ROOT||'';
const canonical=p=>{ const v=fs.realpathSync.native(p); return process.platform==='win32'?v.toLowerCase():v; };
function enabled(){
 try{
  if(!path.isAbsolute(dir||'')||!path.isAbsolute(project)||!secretPattern.test(secret))return false;
  const projectRoot=canonical(project);
  return canonical(path.resolve(__dirname,'../../..'))===projectRoot &&
    canonical(path.dirname(__dirname))===canonical(path.join(projectRoot,'.agents','plugins'));
 }catch{return false;}
}
const mac=data=>crypto.createHmac('sha256',Buffer.from(secret,'hex')).update(data,'utf8').digest('hex');
const safeError=()=>({isError:true,content:[{type:'text',text:'No valid local Stage Relay request.'}]});
const result=value=>({structuredContent:value,content:[{type:'text',text:JSON.stringify(value)}]});
const scope={ui:{visibility:['app']}};
const shape=(properties={},required=[])=>({type:'object',properties,required,additionalProperties:false});
const tools=[
 {name:'sr_private_desktop',description:'Open the locally paired Stage Relay pane.',inputSchema:shape(),
  _meta:{ui:{resourceUri:uri},'com.google.antigravity/ui':{entrypoints:[{type:'aux_pane',title:'Stage Relay Private Desktop'}]}}},
 {name:'sr_private_presence',description:'Confirm that the dedicated desktop panel is open.',inputSchema:shape(),_meta:scope},
 {name:'sr_private_take',description:'Claim one confirmed job from this project only.',inputSchema:shape(),_meta:scope},
 {name:'sr_private_result',description:'Submit the signed local result using the exact job and capability from the user message.',inputSchema:shape(
   {ticket:{type:'string'},cap:{type:'string'},answer:{type:'string',maxLength:64000}},['ticket','cap','answer'])}
];
function readJob(ticket){
 if(!ticketPattern.test(ticket))throw Error('ticket');
 const f=path.join(dir,ticket+'.request.json');
 const fd=fs.openSync(f,'r');
 let envelope;
 try{ const b=Buffer.alloc(1_200_001); const n=fs.readSync(fd,b,0,b.length);
      if(n>=b.length)throw Error('size');
      envelope=JSON.parse(b.subarray(0,n).toString('utf8')); }
 finally{fs.closeSync(fd);}
 if(typeof envelope.data!=='string'||!secretPattern.test(envelope.mac||'')||
    !crypto.timingSafeEqual(Buffer.from(envelope.mac,'hex'),Buffer.from(mac(envelope.data),'hex')))throw Error('signature');
 const j=JSON.parse(envelope.data);
 if(canonical(j.root)!==canonical(project)||j.ticket!==ticket||typeof j.prompt!=='string'||!/^[a-f0-9]{48}$/.test(j.cap||'')||
    !Number.isSafeInteger(j.expires)||j.expires<=Date.now())throw Error('expired');
 return j;
}
function take(){
 for(const f of fs.readdirSync(dir).filter(x=>/^[a-f0-9]{32}\.request\.json$/.test(x)).sort().slice(0,64)){
  const ticket=f.slice(0,32);
  try{
   readJob(ticket);
   fs.closeSync(fs.openSync(path.join(dir,ticket+'.claim'),'wx'));
   const j=readJob(ticket);
   if(j.model) return {ticket:j.ticket,cap:j.cap,model:j.model};
   return {ticket:j.ticket, cap:j.cap, prompt:j.prompt};
  }catch{ /* Never requeue a claim, even if the last read failed. */ }
 }
 return {pending:false};
}
function finish(a){
 if(typeof a.ticket!=='string'||!ticketPattern.test(a.ticket)||typeof a.cap!=='string'||
    typeof a.answer!=='string'||!a.answer.trim()||a.answer.length>64000)throw Error('result');
 const j=readJob(a.ticket);
 if(j.cap!==a.cap||!fs.existsSync(path.join(dir,a.ticket+'.claim')))throw Error('capability');
 if(j.model){
   const proof=JSON.parse(fs.readFileSync(path.join(dir,a.ticket+'.model-ok.json'),'utf8'));
   if(proof.mac!==mac(proof.data))throw Error('model proof');
   const verified=JSON.parse(proof.data);
   if(verified.model!==j.model||verified.ticket!==j.ticket)throw Error('model mismatch');
 }
 const data=JSON.stringify({ticket:a.ticket,cap:a.cap,answer:a.answer});
 const payload=JSON.stringify({data,mac:mac(data)});
 if(Buffer.byteLength(payload)>280000)throw Error('size');
 const temp=path.join(dir,'.'+crypto.randomBytes(16).toString('hex')+'.tmp');
 try{
   fs.writeFileSync(temp,payload,{flag:'wx'});
   fs.linkSync(temp,path.join(dir,a.ticket+'.result.json'));
 }finally{fs.rmSync(temp,{force:true});}
 return {accepted:true};
}
function handle(m,p){
 if(m==='initialize')return {protocolVersion:p.protocolVersion,capabilities:{tools:{},resources:{}},serverInfo:{name:'sr-private-desktop',version:'0.1.0'}};
 if(m==='ping')return {};
 if(m==='tools/list')return {tools};
 if(m==='resources/list')return {resources:[{uri,name:'Stage Relay Private Desktop',mimeType:'text/html;profile=mcp-app'}]};
 if(m==='resources/read'&&p.uri===uri)return {contents:[{uri,mimeType:'text/html;profile=mcp-app',text:fs.readFileSync(path.join(__dirname,'panel.html'),'utf8')}]};
 if(m==='tools/call'){
   try{
    if(p.name==='sr_private_desktop')return result({paired:enabled()});
    if(!enabled())return safeError();
    if(p.name==='sr_private_presence'){
      const data=JSON.stringify({root:project,at:Date.now()});
      const tmp=path.join(dir,'.presence-'+crypto.randomBytes(16).toString('hex')+'.tmp');
      try{
        fs.writeFileSync(tmp,JSON.stringify({data,mac:mac(data)}),{flag:'wx'});
        fs.renameSync(tmp,path.join(dir,'presence.json'));
      }finally{fs.rmSync(tmp,{force:true});}
      return result({connected:true});
    }
    if(p.name==='sr_private_take')return result(take());
    if(p.name==='sr_private_result')return result(finish(p.arguments||{}));
   }catch{return safeError();}
 }
 throw Error('Unsupported method');
}
module.exports={readJob,enabled,canonical,mac,dir,finish};
if(require.main===module)readline.createInterface({input:process.stdin}).on('line',line=>{
 let req;try{req=JSON.parse(line);}catch{return;}
 if(!Object.hasOwn(req,'id'))return;
 let res;try{res={result:handle(req.method,req.params||{})};}
 catch{res={error:{code:-32601,message:'Unsupported method'}};}
 process.stdout.write(JSON.stringify({jsonrpc:'2.0',id:req.id,...res})+'\n');
});
