// Offline synthetic layout test. No panel connection or approval submission.
const {chromium}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const assert=require('node:assert/strict');
const profile=fs.mkdtempSync(path.join(os.tmpdir(),'sr-approval-'));
const root=path.resolve(__dirname,'..');
const read=file=>fs.readFileSync(path.join(root,'web',file),'utf8');
(async()=>{
 let ctx;
 try {
  ctx=await chromium.launchPersistentContext(profile,{channel:'msedge',chromiumSandbox:true,headless:true,timeout:15000});
  const page=await ctx.newPage();
  page.setDefaultTimeout(5000);
  const app=read('app.js').replaceAll('\r\n','\n').split("try {\n  state = await request('/api/state');")[0];
  const code=app + '\nwindow.fixture=(data,mode)=>{state=data; if(mode==="file")approvePrivateFile({dataset:{binding:"d",request:"r",selection:"{}"}});else if(mode==="native")nativeApproval("codex","n");else showParallelCandidate({status:"ready",branch:"main",tasks:[],diff:data.diff});};';
  await page.route('**/*',route=>{
   const file=new URL(route.request().url()).pathname;
   if(file==='/')return route.fulfill({contentType:'text/html',body:read('index.html')});
   if(file==='/app.js')return route.fulfill({contentType:'text/javascript',body:code});
   if(/^\/js\/[\w.-]+\.js$/.test(file))return route.fulfill({contentType:'text/javascript',body:read(file.slice(1))});
   if(file==='/styles.css')return route.fulfill({contentType:'text/css',body:read('styles.css')});
   if(/^\/assets\/[\w.-]+$/.test(file))return route.fulfill({path:path.join(root,'web',file)});
   return route.abort();
  });
  await page.goto('http://sr-qa.invalid/',{timeout:10000});
  const long='很长的测试文本。'.repeat(60)+'x'.repeat(1200)+'\n';
  const data={agents:[{id:'antigravity',name:'Antigravity',app:'antigravity'},{id:'codex',name:'Codex',app:'codex'}],
   private_desks:[{binding:'d',workspace:'D:\\Projects\\Studio\\workspace',pending:[{request:'r',worker:'antigravity',modelLabel:'Gemini 4 Neon · Extra High',files:['src/report.py'],task:'检查报表导出格式与列宽\n'+long.repeat(10)}]}],
   codexNative:[{agent:'codex',approvals:[{key:'n',params:{reason:'核对项目文件',command:long.repeat(8)}}]}],diff:long.repeat(15)};
  for(const [width,height] of [[1626,940],[1080,650],[760,480],[360,560]]){
   await page.setViewportSize({width,height});
   for(const mode of ['file','native','merge']){
    await page.evaluate(([d,m])=>window.fixture(d,m),[data,mode]);
    if(mode==='file'){
      assert.equal(await page.locator('[name=file]').inputValue(),'src/report.py');
      assert.equal(await page.locator('[data-inspect-help]').isVisible(),true);
      assert.equal(await page.locator('[data-export-help]').isVisible(),false);
      const retry=structuredClone(data);
      const retryDraft=retry.private_desks[0].pending[0];
      retryDraft.retryFile='src/report.py';
      retryDraft.retryAccess='inspect';
      await page.evaluate(d=>window.fixture(d,'file'),retry);
      assert.equal(await page.locator('[name=file]').getAttribute('readonly'),'');
      assert.equal(await page.locator('select[name=access]').count(),0);
      assert.equal(await page.locator('#modal-form').evaluate(f=>new FormData(f).get('access')),'inspect');
      retryDraft.retryAccess='export';
      await page.evaluate(d=>window.fixture(d,'file'),retry);
      assert.equal(await page.locator('#modal-form').evaluate(f=>new FormData(f).get('access')),'export');
      assert.equal(await page.locator('[data-export-help]').isVisible(),true);
      assert.equal(await page.locator('[data-inspect-help]').isVisible(),false);
      const multi=structuredClone(data);
      multi.private_desks[0].pending[0].files.push('lib/test.py');
      await page.evaluate(d=>window.fixture(d,'file'),multi);
      assert.equal(await page.locator('[name=file]').inputValue(),'');
      await page.locator('[data-file-choice]').last().click();
      assert.equal(await page.locator('[name=file]').inputValue(),'lib/test.py');
      const file=page.locator('[name=file]');
      await file.fill('demo.mp4');
      const media=page.locator('[name=access]');
      assert.equal(await media.inputValue(),'inspect');
      assert(await media.isVisible());
      await media.selectOption('export');
      await file.fill('demo.png');
      assert.equal(await media.inputValue(),'inspect');
      await file.fill('demo.txt');
      assert.equal(await media.inputValue(),'inspect');
      await page.evaluate(d=>window.fixture(d,'file'),data);
    }
    for(const expanded of (mode==='file'?[false,true]:[false])){
     if(expanded)await page.locator('#modal summary').click();
     const check=await page.locator('#modal').evaluate(el=>{
      const footer=el.querySelector('.form-actions'),body=el.querySelector('.modal-fields');
      const over=[el,...el.querySelectorAll('*')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+1).map(n=>n.tagName+'.'+n.className);
      const pos=footer.getBoundingClientRect();body.scrollTop=body.scrollHeight;
      return {over,pinned:pos.bottom<=innerHeight&&pos.top===footer.getBoundingClientRect().top,body:body.clientHeight};
     });
     console.log(width,mode,expanded,check);
     assert.deepEqual(check.over,[]);assert(check.pinned&&check.body>90);
    }
   }
  }
 } finally {if(ctx)await ctx.close();fs.rmSync(profile,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1});

