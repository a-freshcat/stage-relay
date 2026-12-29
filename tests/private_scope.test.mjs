import assert from 'node:assert/strict';
import test from 'node:test';
import {privateScope, privateTool} from '../integrations/dsh/private.mjs';

test('private supervisor cannot read or post to regular projects, even from a stale tool call', () => {
  const names = ['relay_inbox','relay_project_message','relay_send_message','relay_event','relay_list']
    .map(name => 'mcp__stage-relay-deepseek__' + name);
  const tools = [...names,'relay_private_order','read','mcp__other__relay_list'];
  const supervisor = {id:'supervisor'}, regular = {id:'regular'};
  let denied = [];
  let guard;
  supervisor.ctx = {tools:{restrict:({deny})=>{
    denied = deny;
    return () => {denied = [];};
  }}};
  const scope = privateScope({
    agents:{get:id => id === supervisor.id ? supervisor : regular},
    tools:{guard:fn=>{guard=fn;}, definitions:agent => tools
      .filter(name=>agent!==supervisor || !denied.includes(name)).map(name=>({name}))}
  });
  scope.update({supervisor:'desk'});
  assert.deepEqual(scope.status(supervisor),{privateTool:true,projectTools:0,globalProjectTools:names.length});
  assert.deepEqual([...denied].sort(),[...names].sort());
  for (const name of names) {
    assert.match(guard({agent:supervisor,name}), /relay_private_order/);
    assert.equal(guard({agent:regular,name}), undefined);
  }
  assert.equal(guard({agent:supervisor,name:'read'}), undefined);
  scope.update({});
  assert.deepEqual(denied, []);
  assert.equal(guard({agent:supervisor,name:names[0]}), undefined);
  scope.update({supervisor:'desk'});
  scope.clear();
  assert.deepEqual(denied, []);
});

test('OK relay is a private proposal awaiting panel approval', async () => {
  const calls = [];
  const tool = privateTool(x=>x,agent=>agent.id==='supervisor'?'desk':undefined,async (action,args)=>{
    calls.push([action,args]);
    return {status:'pending'};
  });
  const input = {operation:'new',worker:'codex',task:'请只回复 OK'};
  await assert.rejects(tool.execute(input,{agent:{id:'regular'}}));
  const result = await tool.execute(input,{agent:{id:'supervisor'},callId:'once'});
  assert.equal(JSON.parse(result).status,'pending');
  assert.equal(calls.length,1);
  assert.equal(calls[0][0],'private_order');
  assert.equal(calls[0][1].task,input.task);
});

test('only an explicit return can request a private revision',async()=>{
 const {returnPrompt}=await import('../integrations/dsh/private.mjs');
 const notice={id:'order_test',returnId:'edit_test',task:'do not forward'};
 const text=returnPrompt(notice,true);
 assert.match(text,/隐私保护/);
 assert.match(text,/operation=split/);
 assert.ok(!text.includes(notice.task));
 const calls=[];
 const tool=privateTool(x=>x,()=> 'desk',async (_,args)=>{calls.push(args);return {status:'pending'};});
 const exec={agent:{id:'supervisor'}};
 await assert.rejects(tool.execute({operation:'split',task:'x'},exec));
 await tool.execute({...notice,task:'normalize',operation:'split',worker:'codex'},exec);
 assert.deepEqual(calls,[{operation:'split',id:notice.id,returnId:notice.returnId,task:'normalize',session:'supervisor',binding:'desk'}]);
});

test('optional supervisor-only group and step tags pass through relay_private_order', async () => {
  const calls = [];
  const tool = privateTool(x => x, () => 'desk', async (_, args) => {
    calls.push(args);
    return {status: 'pending'};
  });
  await tool.execute(
    {operation: 'new', worker: 'codex', task: 'parse json safely', group: ' 登录重构 ', step: ' 1/3 '},
    {agent: {id: 'supervisor'}, callId: 'c2'},
  );
  assert.equal(calls.length, 1);
  assert.equal(calls[0].group, '登录重构');
  assert.equal(calls[0].step, '1/3');
});
