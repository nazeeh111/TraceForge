const assert=require("node:assert/strict");
const fs=require("node:fs");
const {audit,probe,records,keepReason}=require("./viewer.js");
const source=fs.readFileSync(__dirname+"/index.html","utf8");
const data=JSON.parse(source.split('id="measurements" type="application/json">')[1].split("</script>")[0]);
assert.equal(audit(data),true);
for(let x=0;x<256;x++)for(let y=0;y<256;y++){
  let m=probe(x,y,true);assert.equal(m.add,m.union);assert.equal(m.overlap,0);
  m=probe(x,y,false);assert.equal(m.add===m.union,(x&y)===0);
}
for(let [key,rs] of Object.entries(data.runs)){
  assert.equal(records(data,key,"all").length,181);
  for(let r of rs){
    assert.ok(keepReason[r[6]]);
    if(r[7])assert.deepEqual(data.steps[r[7]].verdicts,["unsat","unsat","unsat","proved"]);
    if(r[6]==="accept")assert.ok(r[2]>r[3]&&Math.min(r[4],r[5])>=50);
  }
}
console.log("All summary views, 9,618 outcomes and 131,072 operand checks passed.");
