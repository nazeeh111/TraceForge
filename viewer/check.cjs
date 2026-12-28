const assert=require("node:assert/strict");
const fs=require("node:fs");
const {audit,probe,records,keepReason}=require("./viewer.js");
const source=fs.readFileSync(__dirname+"/index.html","utf8");
const panels=JSON.parse(source.split('id="measurements" type="application/json">')[1].split("</script>")[0]);
let count=0;
for(const [label,designs,methods] of [["primary",181,42],["followup",128,52]]) {
  const data=panels[label];
  assert.equal(audit(data),true);
  assert.equal(data.cases.length,designs);
  assert.equal(Object.keys(data.runs).length,methods);
  assert.match(data.archive,/\/tree\/[a-f0-9]{40}$/);
  for(const [key,rs] of Object.entries(data.runs)){
    assert.equal(records(data,key,"all").length,designs);
    assert.equal(rs.length,designs+48);
    for(const r of rs){
      count++;
      assert.ok(keepReason[r[6]]);
      if(r[7]) {
        const step=data.steps[r[7]];
        assert.deepEqual(step.verdicts,["unsat","unsat","unsat","proved"]);
        assert.ok(step.url.includes("/proofs/steps/"+r[7]));
        assert.equal(step.url.includes("/followup/"),label==="followup");
      }
      if(r[6]==="accept")assert.ok(r[2]>r[3]&&Math.min(r[4],r[5])>=50);
    }
  }
}
for(let x=0;x<256;x++)for(let y=0;y<256;y++){
  let m=probe(x,y,true);assert.equal(m.add,m.union);assert.equal(m.overlap,0);
  m=probe(x,y,false);assert.equal(m.add===m.union,(x&y)===0);
}
assert.equal(count,18770);
console.log("All summary views, 18,770 outcomes and 131,072 operand checks passed.");
