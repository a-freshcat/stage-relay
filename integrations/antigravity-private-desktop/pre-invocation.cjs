'use strict';
const fs=require('node:fs'), path=require('node:path');
const {authorize}=require('./model-proof.cjs');
const {readJob,enabled,canonical,mac,dir}=require('./server.cjs');
const registryMarker='SR-DESKTOP-INSPECT-MODEL-V2';
function registry(h){
 if(h.lastUserInput!==registryMarker)return null;
 const stop=text=>({terminationBehavior:'terminate',injectSteps:[{errorMessage:{userMessage:text}}]});
 try{
  if(!enabled()||h.hookEventName!=='PreInvocation'||!Array.isArray(h.workspacePaths)||
     h.workspacePaths.length!==1||!h.workspacePaths[0]||
     canonical(h.cwd)!==canonical(process.env.STAGE_RELAY_DESKTOP_PROJECT_ROOT)||
     canonical(h.workspacePaths[0])!==canonical(h.cwd)||
     typeof h.modelName!=='string'||!/^[A-Za-z0-9][A-Za-z0-9._-]{0,140}$/.test(h.modelName))
   return stop('SR 未验证到桌面项目或模型，没有调用模型。');
  const name=h.modelName,file=path.join(dir,'model-catalog.json');
  let models=[];
  try{
    const o=JSON.parse(fs.readFileSync(file,'utf8'));
    if(o.mac===mac(o.data))models=JSON.parse(o.data).models;
  }catch(e){if(e.code!=='ENOENT')throw e;}
  if(!models.some(x=>x.slug===name))models.push({slug:name,label:name});
  const data=JSON.stringify({models});
  const tmp=file+'.'+require('node:crypto').randomBytes(16).toString('hex');
  try{fs.writeFileSync(tmp,JSON.stringify({data,mac:mac(data)}),{flag:'wx'});fs.renameSync(tmp,file);}
  finally{fs.rmSync(tmp,{force:true});}
  return stop('已登记桌面实际模型：'+name+'。此检查没有调用模型。');
 }catch{return stop('SR 无法登记桌面模型，没有调用模型。');}
}

function admit(j,conversationId,model){
 const file=path.join(dir,j.ticket+'.model-ok.json');
 try{
  const row=JSON.parse(fs.readFileSync(file,'utf8'));
  if(row.mac!==mac(row.data))return 'invalid';
  const p=JSON.parse(row.data);
  return p.conversationId===conversationId&&p.model===model&&p.ticket===j.ticket?'repeat':'invalid';
 }catch(e){if(e.code!=='ENOENT')return 'invalid';}
 if(!fs.existsSync(path.join(dir,j.ticket+'.claim')))return 'invalid';
 const data=JSON.stringify({ticket:j.ticket,model,conversationId});
 try{fs.writeFileSync(file,JSON.stringify({data,mac:mac(data)}),{flag:'wx'});}
 catch{return 'invalid';}
 return 'first';
}
try{
 const input=JSON.parse(fs.readFileSync(0,'utf8'));
 const scope=(ticket)=>{if(!enabled())throw Error('not paired');return readJob(ticket);};
 process.stdout.write(JSON.stringify(registry(input)||authorize(input,scope,admit,canonical)));
}catch{process.stdout.write('{}');}
