// Exercise the checked-in report's clock slider with a tiny offline DOM.
// Use only on this project's own generated files. This is not a browser test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
let checked = 0, thresholds = 0;
for (const group of ['rtl', 'portable']) {
  const dir = path.join(__dirname,'..','proofs',group);
  for (const name of fs.readdirSync(dir)) {
    const job = path.join(dir,name);
    if (!fs.statSync(job).isDirectory()) continue;
    const report = JSON.parse(fs.readFileSync(path.join(job,'report.json'),'utf8'));
    const page = fs.readFileSync(path.join(job,'report.html'),'utf8');
    assert(!page.match(/<script[^>]+src|<iframe|<img/i));
    assert(page.includes(report.source_sha256) && page.includes('Verified replacement'));
    for (const [_,rel] of page.matchAll(/href="([^"]+)"/g)) {
      assert.equal(path.basename(rel),rel);
      assert(fs.statSync(path.join(job,rel)).isFile());
    }
    const scripts = Array.from(page.matchAll(/<script>([\s\S]*?)<\/script>/g));
    assert.equal(scripts.length,1);
    const rows = Array.from(page.matchAll(/<tr data-limit="([^"]+)">/g),m=>({
      dataset:{limit:m[1]}, classList:{toggle(k,v){assert.equal(k,'hold');this.hold=v;}}
    }));
    const truth = report.before.map((v,i)=>Math.min(v.fmax_mhz,report.after[i].fmax_mhz));
    assert.deepEqual(rows.map(x=>Number(x.dataset.limit)),truth);
    let callback;
    const fields = {'#fits':{},'#requested':{},'#target':{
      value:String(report.mhz),addEventListener(event,fn){assert.equal(event,'input');callback=fn;}
    }};
    const document = {querySelector(sel){return fields[sel];},querySelectorAll(sel){
      assert.equal(sel,'[data-limit]');return rows;
    }};
    vm.runInNewContext(scripts[0][1],{document},{timeout:1000});
    for(const t of [report.mhz, ...truth.flatMap(x=>[Math.floor(x),Math.ceil(x)])]) {
      fields['#target'].value=String(t);
      callback();
      assert.equal(fields['#requested'].textContent,t+' MHz');
      assert.equal(fields['#fits'].textContent,truth.filter(x=>x>=t).length+' of '+truth.length+' pairs meet this clock');
      rows.forEach((x,i)=>assert.equal(x.classList.hold,truth[i]<t));
      thresholds++;
    }
    checked++;
  }
}
assert.equal(checked,13);
console.log(JSON.stringify({checked,thresholds}));
