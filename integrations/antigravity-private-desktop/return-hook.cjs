'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {readJob,enabled,canonical,mac,dir,finish}=require('./server.cjs');
const rx=/^SR-DESKTOP-ORDER-V2 ([0-9a-f]{32}) ([0-9a-f]{48})$/;
const id=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i;
function scope(h){
 if(!enabled()||!Array.isArray(h.workspacePaths)||h.workspacePaths.length!==1||!id.test(h.conversationId))return null;
 if(canonical(h.cwd)!==canonical(h.workspacePaths[0])||canonical(h.cwd)!==canonical(process.env.STAGE_RELAY_DESKTOP_PROJECT_ROOT))return null;
 let marker=typeof h.lastUserInput==='string'&&h.lastUserInput.match(rx);
 let candidates=marker?[marker[1]+'.model-ok.json']:fs.readdirSync(dir).filter(x=>/^[a-f0-9]{32}\.model-ok\.json$/.test(x)).slice(0,64);
 for(const item of candidates){
  try{
   const env=JSON.parse(fs.readFileSync(path.join(dir,item),'utf8'));
   if(env.mac!==mac(env.data))continue;
   const proof=JSON.parse(env.data);
   if(proof.conversationId!==h.conversationId||proof.model!==h.modelName)continue;
   const job=readJob(proof.ticket);
   if(job.model!==proof.model||job.result_mode!=='transcript'||(marker&&job.cap!==marker[2]))continue;
   return job;
  }catch{}
 }
 return null;
}
function answerFrom(rows,j){
 const marked='<USER_REQUEST>\nSR-DESKTOP-ORDER-V2 '+j.ticket+' '+j.cap+'\n</USER_REQUEST>';
 const i=rows.findLastIndex(row=>row.type==='USER_INPUT'&&row.source==='USER_EXPLICIT'&&typeof row.content==='string'&&row.content.replace(/\r\n/g,'\n').startsWith(marked+'\n'));
 if(i<0||rows.slice(i+1).some(r=>r.type==='USER_INPUT'&&r.source==='USER_EXPLICIT'))return;
 const final=rows.slice(i+1).at(-1);
 if(!final||final.type!=='PLANNER_RESPONSE'||final.source!=='MODEL'||final.status!=='DONE'||final.model!==j.model||final.tool_calls?.length||typeof final.content!=='string')return;
 const answer=final.content.trim();
 if(answer&&answer.length<=64000)return answer;
}
function allowedFile(h,files){
 if(!files)return false;
 const name=h.toolCall?.name||h.toolName;
 const arg=h.toolCall?.args||h.toolInput;
 if(!arg||typeof arg!=='object')return false;
 const read=name==='view_file'||name==='read_file';
 if(!read&&name!=='write_to_file'&&name!=='write_file')return false;
 const dest=read?files.input:files.output;
 if(!dest||!path.isAbsolute(dest)||path.dirname(dest)!==path.dirname(files.input))return false;
 const norm=p=>process.platform==='win32'?path.resolve(p).toLowerCase():path.resolve(p);
 const values=['Path','AbsolutePath','TargetFile','path','file_path'].filter(k=>Object.hasOwn(arg,k)).map(k=>arg[k]);
 if(!values.length||values.some(v=>typeof v!=='string'||!path.isAbsolute(v)||norm(v)!==norm(dest)))return false;
 const dir=path.dirname(dest);
 if(!/^sr-order-[A-Za-z0-9_-]+$/.test(path.basename(dir)))return false;
 if(canonical(path.dirname(dir))!==canonical(os.tmpdir())||fs.lstatSync(dir).isSymbolicLink())return false;
 if(!read)return !fs.existsSync(dest)&&arg.Overwrite!==true&&typeof (arg.CodeContent??arg.Content??arg.content)==='string';
 const st=fs.lstatSync(dest);
 return st.isFile()&&!st.isSymbolicLink()&&st.nlink===1;
}
function processHook(h){
 const deny={decision:'deny',reason:'Only the single approved native input and output are allowed.'};
 const j=scope(h);
 if(!j)return h.hookEventName==='PreToolUse'&&rx.test(h.lastUserInput||'')?deny:{};
 if(h.hookEventName==='PreToolUse'){
   try{return allowedFile(h,j.files)?{}:deny;}catch{return deny;}
 }
 if(h.hookEventName!=='Stop'||h.fullyIdle!==true||h.terminationReason!=='NO_TOOL_CALL'||h.error)return {};
 try{
  const expected=path.join(os.homedir(),'.gemini','antigravity','brain',h.conversationId,'.system_generated','logs','transcript.jsonl');
  if(canonical(h.transcriptPath)!==canonical(expected))return {};
  for(let k=0;k<8;k++){
   const st=fs.statSync(expected);
   if(!st.isFile()||st.size>4_000_000)return {};
   const rows=fs.readFileSync(expected,'utf8').trim().split(/\r?\n/).map(l=>JSON.parse(l));
   const answer=answerFrom(rows,j);
   if(answer){finish({ticket:j.ticket,cap:j.cap,answer});break;}
   Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,100);
  }
 }catch{}
 return {};
}
module.exports={answerFrom,allowedFile};
if(require.main===module){
 try{process.stdout.write(JSON.stringify(processHook(JSON.parse(fs.readFileSync(0,'utf8')))));}
 catch{process.stdout.write('{}');}
}
