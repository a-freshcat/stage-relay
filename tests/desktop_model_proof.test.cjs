'use strict';
const test=require('node:test'), assert=require('node:assert/strict');
const {authorize,marker}=require('../integrations/antigravity-private-desktop/model-proof.cjs');
const ticket='a'.repeat(32), cap='b'.repeat(48), root='dedicated empty project', model='gemini-4-hydrogen-medium';
const job={ticket,cap,root,model,prompt:'sensitive synthetic task'};
const hook={hookEventName:'PreInvocation',lastUserInput:marker(ticket,cap),workspacePaths:[root],cwd:root,
            conversationId:'0a012720-631f-4ede-8d34-343ec9c10422',modelName:model};
test('never put the task in the native message before desktop model proof',()=>{
 assert.equal(hook.lastUserInput.includes(job.prompt),false);
 let seen=0;
 for(const h of [{...hook,modelName:'gemini-4-neon-xhigh'},{...hook,modelName:undefined},
                {...hook,workspacePaths:[root,'another']},{...hook,cwd:'unrelated'},
                {...hook,lastUserInput:marker(ticket,'c'.repeat(48))}]){
  const r=authorize(h,()=>job,()=>{seen++;return 'first';},x=>x);
  assert.equal(r.terminationBehavior,'terminate');
  assert.equal(JSON.stringify(r).includes(job.prompt),false);
 }
 assert.equal(seen,0);
});
test('only first invocation of the exact selected model and project gets task',()=>{
 const call=phase=>authorize(hook,()=>job,()=>phase,x=>x);
 assert.match(call('first').injectSteps[0].userMessage,/sensitive synthetic task/);
 assert.deepEqual(call('repeat'),{});
 assert.equal(call('no').terminationBehavior,'terminate');
 assert.deepEqual(authorize({...hook,lastUserInput:'unrelated'},()=>{throw Error('never read it');}),{});
});


test('native receipt reads only final text in the exact proved turn and model', () => {
 const {answerFrom}=require('../integrations/antigravity-private-desktop/return-hook.cjs');
 const job={ticket:'d'.repeat(32),cap:'e'.repeat(48),model:'gemini-4-neon-medium'};
 const original={type:'USER_INPUT',source:'USER_EXPLICIT',content:
    '<USER_REQUEST>\nSR-DESKTOP-ORDER-V2 '+job.ticket+' '+job.cap+'\n</USER_REQUEST>\n<ADDITIONAL_METADATA>later'};
 const answer={type:'PLANNER_RESPONSE',source:'MODEL',status:'DONE',model:job.model,content:'OK'};
 assert.equal(answerFrom([original,answer],job),'OK');
 assert.equal(answerFrom([original,{...answer,model:'other'}],job),undefined);
 assert.equal(answerFrom([original,{...original,content:'some later request'},answer],job),undefined);
 assert.equal(answerFrom([original,{...answer,tool_calls:[{}]}],job),undefined);
 assert.equal(answerFrom([answer],job),undefined);
});
