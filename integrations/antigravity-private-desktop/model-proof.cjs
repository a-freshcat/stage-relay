'use strict';
// Pure admission logic for Antigravity's documented PreInvocation hook.
// The queue payload is deliberately unavailable in the UI message.
const id=/^[0-9a-f]{32}$/;
const cap=/^[0-9a-f]{48}$/;
const model=/^[A-Za-z0-9][A-Za-z0-9._-]{0,140}$/;
const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const kind='SR-DESKTOP-ORDER-V2';
function marker(ticket, token) {
 if(!id.test(ticket)||!cap.test(token))throw Error('invalid fixture marker');
 return kind+' '+ticket+' '+token;
}
function block(reason) {
 return {terminationBehavior:'terminate',injectSteps:[{errorMessage:{userMessage:reason}}]};
}
function authorize(hook, read, admit, canonical){
 try {
   const text=hook.lastUserInput;
   if(typeof text!=='string'||!text.startsWith(kind))return {};
   const m=text.match(/^SR-DESKTOP-ORDER-V2 ([0-9a-f]{32}) ([0-9a-f]{48})$/);
   if(!m||hook.hookEventName!=='PreInvocation'||!uuid.test(hook.conversationId||''))return block('SR 派单标记无效。');
   const j=read(m[1]);
   if(j.cap!==m[2]||j.ticket!==m[1]||!model.test(j.model||'')||
      !Array.isArray(hook.workspacePaths)||hook.workspacePaths.length!==1||
      canonical(hook.workspacePaths[0])!==canonical(j.root)||canonical(hook.cwd)!==canonical(j.root))
      return block('SR：未验证到唯一专用项目，未提交正文。');
   if(hook.modelName!==j.model)return block('SR：桌面模型和工单所选模型不一致，未提交正文。');
   const phase=admit(j,hook.conversationId,hook.modelName);
   if(phase==='repeat')return {};
   if(phase!=='first')return block('SR：此工单已被另一会话领取，未提交正文。');
   if(j.result_mode==='transcript'&&j.files)return {injectSteps:[{userMessage:
     'Use only the native file-reading tool for the specified input and only the native file-writing tool for an authorized output. Never run commands. If unavailable, report it.\n'+j.prompt}]};
   if(j.result_mode==='transcript')return {injectSteps:[{userMessage:
     'This confirmed Stage Relay ticket is text-only. Do not inspect files or call any tool. Reply directly with only the result.\n'+j.prompt}]};
   return {injectSteps:[{userMessage:
      '执行以下已确认的私密工单。不要读取项目文件、不要执行命令。完成后只调用 sr_private_result，ticket='+j.ticket+
      '，cap='+j.cap+'，answer 为结果。\n'+j.prompt}]};
 }catch{return block('SR：未能认证工单或桌面状态，未提交正文。');}
}
module.exports={authorize,marker};
