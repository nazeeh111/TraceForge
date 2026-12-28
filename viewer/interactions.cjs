// Optional UI tests using jsdom. Execute only this project's offline build.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const {JSDOM,VirtualConsole}=require("jsdom");
const errors=[];
let lastDownload;
const events=new VirtualConsole();
events.on("jsdomError",e=>errors.push(e.message));
events.on("error",e=>errors.push(String(e)));
const dom=new JSDOM(fs.readFileSync(__dirname+"/index.html","utf8"),{
  runScripts:"dangerously",virtualConsole:events,
  beforeParse(window){
    // The emulator does not implement the operating system's save dialog.
    window.URL.createObjectURL=blob=>{lastDownload=blob;return "blob:offline";};
    window.URL.revokeObjectURL=()=>{};
    window.HTMLAnchorElement.prototype.click=function(){assert.ok(this.download.endsWith(".csv"));};
    if(!window.HTMLDialogElement.prototype.showModal){
      window.HTMLDialogElement.prototype.showModal=function(){this.open=true;};
      window.HTMLDialogElement.prototype.close=function(){this.open=false;};
    }
  }
});
const w=dom.window,d=w.document;
const el=k=>d.getElementById(k),text=k=>el(k).textContent;
const change=(id,x)=>{el(id).value=String(x);el(id).dispatchEvent(new w.Event(id==="query"?"input":"change",{bubbles:true}));};
const click=selector=>{const b=d.querySelector(selector);assert.ok(b,selector);b.click();};
assert.deepEqual(errors,[]);
assert.ok(text("stats").includes("0.034%"));
assert.match(text("runNote"),/^3 of 181/);
assert.match(text("equation"),/253.*253.*Equal/);
click("#direct");
assert.ok(text("equation").includes("Mismatch"));
for(const b of d.querySelectorAll('#bits button[aria-pressed="true"]'))b.click();
assert.match(text("equation"),/0 \+ 0 = 0/);
click('[data-word="a"][data-index="0"]');
click('[data-word="b"][data-index="0"]');
assert.match(text("equation"),/1 \+ 1 = 2.*1 \| 1 = 1.*Mismatch/);
click("#masked");
assert.match(text("equation"),/1 \+ 0 = 1.*Equal/);
click("#reset");
assert.match(text("equation"),/253/);
change("query","llvm_add_add_and_xor");
change("status","accept");
assert.equal(d.querySelectorAll("tbody tr").length,1);
click("#rows .case");
assert.equal(text("subject"),"llvm_add_add_and_xor");
assert.match(text("evidence"),/33 → 26/);
assert.match(text("evidence"),/Guard · .*&/);
assert.equal(d.querySelectorAll("#evidence .checkrow").length,4);
el('detail').close();
click("#download");
assert.ok(lastDownload.size>100);
change("query","none_returned");
assert.match(text("rows"),/No circuits/);
assert.ok(el("download").disabled);
change("query","");change("status","");
click("#next");assert.match(text("range"),/^11–20/);
click("#prev");assert.match(text("range"),/^1–10/);
click('th [data-sort="before"]');assert.equal(d.querySelector('th [data-sort="before"]').parentElement.getAttribute("aria-sort"),"descending");
change("policy","expert");assert.ok(el("seed").disabled);
assert.match(text("runNote"),/^18 of 181/);
change("policy","witness");change("seed","71");
assert.match(text("runNote"),/^1 of 181/);
for(const x of ["all","llvm","apps","confirmation"]){
 change("scope",x);
 for(const m of ["source","rate","gain"]){
  change("metric",m);
  for(const v of ["binary","witness","random","success"]){
   click('[data-key="'+v+'"]');
   assert.equal(el("policy").value,v);
   assert.ok(!/NaN|undefined/.test(text("stats")+text("bars")));
  }
 }
}
assert.match(text("runNote"),/^0 of 6/);
change("scope","all");
for(const opt of [...el("policy").options]){
 change("policy",opt.value);
 if(!el("seed").disabled)for(const s of [11,23,37,53,71])change("seed",s);
 assert.equal(d.querySelectorAll("tbody tr").length,10);
 assert.ok(!/NaN|undefined/.test(text("runNote")));
}
change("scope","followup");
assert.equal(d.querySelectorAll("#bars button").length,5);
assert.equal(el("policy").value,"uniform");
assert.ok(text("scopeInfo").includes("128 designs"));
assert.match(text("runNote"),/of 128 improved/);
assert.ok(text("stats").includes("34.2"));
assert.ok(!text("stats").includes("NaN"));
for(const key of ["witness","random","success","binary","uniform"]){
  click('[data-key="'+key+'"]');
  assert.equal(el("policy").value,key);
}
change("policy","expert+uniform");
assert.match(text("runNote"),/of 128 improved/);
for(const opt of [...el("policy").options]){
  change("policy",opt.value);
  if(!el("seed").disabled)for(const seed of [11,23,37,53,71])change("seed",seed);
  assert.equal(d.querySelectorAll("tbody tr").length,10);
}
change("policy","uniform");
assert.equal(d.querySelector('#bars [aria-pressed="true"]').dataset.key,"uniform");
change("scope","all");
assert.equal(d.querySelectorAll("#bars button").length,4);
assert.equal(el("policy").value,"success");
assert.equal(el("policy").querySelector('[value="uniform"]'),null);
assert.equal(errors.length,0);
w.close();
console.log("DOM checks passed. Covered bit toggles, metrics, 42 primary and 52 follow-up runs across five views, filters, sort, paging, proof detail and CSV generation.");
