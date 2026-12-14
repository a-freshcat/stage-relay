'use strict';
// Optional, explicitly configured test directory; never accepts a caller-supplied path.
const fs=require('node:fs'), path=require('node:path');
const dir=process.env.SR_DESKTOP_SMOKE_DIR;
const active=new Map();
const id=/^[a-f0-9]{32}$/;
function claim(){
  if(!dir || !path.isAbsolute(dir)) return null;
  const req=path.join(dir,'request.json'), claimed=path.join(dir,'claimed.json');
  { const h=fs.openSync(req,'r');
    try {
      const buf=Buffer.alloc(1025);
      const n=fs.readSync(h,buf,0,buf.length);
      if(n>1024) return null;
      const p=JSON.parse(buf.subarray(0,n).toString('utf8'));
      if(Object.keys(p).sort().join(',')!=='expires,kind,receipt' || p.kind!=='synthetic-ok-v1' ||
          typeof p.receipt!=='string' || !id.test(p.receipt) || !Number.isSafeInteger(p.expires) ||
          p.expires<=Date.now() || p.expires>Date.now()+300000) return null;
      // Reserve once even if the host disconnects after claiming.
      const fd=fs.openSync(claimed,'wx');
      fs.closeSync(fd);
      active.set(p.receipt,p.expires);
      return p.receipt;
    } finally{ fs.closeSync(h); }
  }
}
function finish(receipt,answer){
  const expires=active.get(receipt);
  if(!expires || expires<=Date.now() || answer!=='OK')return false;
  const fd=fs.openSync(path.join(dir,receipt+'.result.json'),'wx');
  try{fs.writeFileSync(fd,JSON.stringify({receipt,answer}));}
  finally{fs.closeSync(fd);}
  active.delete(receipt);
  return true;
}
module.exports={claim,finish};
