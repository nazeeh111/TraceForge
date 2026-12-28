"use strict";
const ARMS = ["success","binary","witness","random"];
const armsFor = db => db.second ? [...ARMS,"uniform"] : ARMS;
const LABEL = {success:"Success only", binary:"Pass/fail", witness:"First witness", random:"Random input", uniform:"Random witness",
  expert:"Expert rules",full:"Full enumeration",cheap:"Cheapest three",simulate:"Screened three",
  cegis:"Adaptive three",unfitted:"Unfitted decoder",forest:"Extra Trees",boost:"Boosted trees",
  "expert+witness":"Expert + first witness","expert+uniform":"Expert + random witness",empty:"No rules"};
const DESCRIPTIONS = {success:"Learn only from successful choices",binary:"Penalize the proposals that failed",
  uniform:"Draw one random legal disagreement per failed choice and rule out all choices it contradicts",
  witness:"Use the first legal disagreement to rule out other wrong answers",random:"Test other choices on one random legal input per failure"};
const SEEDS = [11,23,37,53,71];
const mean = xs => xs.reduce((a,b)=>a+b,0)/xs.length;
const num = (v,k=0)=>v===null?"—":v.toFixed(k);
const matches = (c,scope) => scope==="all" || c.kind===scope || c.panel===scope;
const escaped = x => String(x).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
const keepReason = {accept:"Replaced",unchanged:"No rewrite",area:"No area gain",unmeasured:"Missing timing",timing:"Timing missed",uncertain:"Proof uncertain"};
const FITS = new Set([...ARMS,"uniform","forest","boost","expert+witness","expert+uniform"]);
const idFor = (arm,seed) => FITS.has(arm)?arm+"-"+seed:arm;
const gain = (before,after,status) => status==="accept"?100*(before-after)/before:0;

function records(db,tag,scope){
  return db.runs[tag].filter(r=>r[1]===19 && matches(db.cases[r[0]],scope))
    .map(([id,,before,after,oldMHz,newMHz,status,proof,cpu,seen,skipped])=>{
      const c=db.cases[id];
      return {id,name:c.id,before,after,oldMHz,newMHz,status,proof,cpu,seen,skipped,
        pct:gain(before,after,status),cells:status==="accept"?before-after:0};
    });
}
function score(db,arm,scope){
  const sets=SEEDS.map(seed=>{
    const tag=idFor(arm,seed);
    const rows=records(db,tag,scope);
    const [source,cost]=db.budget[tag];
    const used = new Set(rows.filter(r=>r.cells>0).map(r=>db.steps[r.proof].rule.replace(/_[us]\d+$/,"")));
    return {source,cost,rate:used.size/cost,gain:mean(rows.map(r=>r.pct)),wins:rows.filter(r=>r.cells>0).length,
      useful:used.size, n:rows.length};
  });
  return Object.fromEntries(Object.keys(sets[0]).map(key=>[key,mean(sets.map(r=>r[key]))]));
}
function probe(a,b,masked){
  const t=masked?(~a & b & 255):b;
  const overlap=a&t;
  return {a,b,t,overlap,add:(a+t)&255,union:a|t};
}
function audit(db){
  for(const group of Object.keys(db.expected)){
    for(const arm of Object.keys(db.expected[group])){
      const s=score(db,arm,group);
      const expected=db.expected[group][arm];
      if([s.source,s.rate,s.gain].some((x,i)=>!Number.isFinite(x)||Math.abs(x-expected[i])>1e-8))
        throw new Error("Summary differs from the released data");
    }
  }
  return true;
}

function start(datasets){
  let db=datasets.primary;
  const el=id=>document.getElementById(id);
  const opts=keys=>keys.map(k=>'<option value="'+k+'">'+escaped(LABEL[k]||String(k))+'</option>').join("");
  const scope=el("scope"),metric=el("metric"),policy=el("policy"),seed=el("seed"),filter=el("status"),q=el("query");
  let active="witness",a=173,b=85,masked=true,page=0,order="pct",descending=true,visible=[];
  const size=10;
  const cohort = () => scope.value==="followup"?"all":scope.value;
  function selectPanel(){
    const other=scope.value==="followup";
    db=other?datasets.followup:datasets.primary;
    policy.innerHTML=opts(Object.keys(LABEL).filter(k=>idFor(k,11) in db.runs));
    policy.value=other?"uniform":"success";
    active=other?"uniform":"witness";
    el("archive").href=db.archive;
    q.value="";filter.value="";
  }
  selectPanel();
  seed.innerHTML=opts(SEEDS);
  for(const option of scope.options) option.textContent+=" ("+(option.value==="followup"?datasets.followup.cases.length:db.cases.filter(c=>matches(c,option.value)).length)+")";

  function comparison(){
    const all=armsFor(db).map(key=>({key,...score(db,key,cohort())}));
    const s=all.find(o=>o.key===active),m=metric.value;
    const format=(k,v)=>num(v,k==="source"?1:3)+(k==="gain"?"%":"");
    const amounts=[["Mean area saved",format("gain",s.gain)],["Proved source rules",num(s.source,1)],
                   ["Useful rules / CPU s",num(s.rate,3)],["Discovery CPU",num(s.cost,2)+" s"]];
    el("arm").textContent=LABEL[active]+(active==="witness"?" feedback":"");
    el("scopeInfo").textContent=s.n+" designs · Mean of five matched fits";
    el("finding").textContent=db.second?"No decoder saved area on the new families. One expert rule did.":scope.value==="confirmation"?"No method improved any of the six additional functions":
      "First witnesses yielded more rules. Pass/fail saved more area.";
    if(scope.value==="apps")el("finding").textContent="First witnesses improved one authored application on two of five seeds";
    el("stats").innerHTML=amounts.map(([label,value])=>'<div class="stat"><span>'+label+'</span><strong>'+value+'</strong></div>').join("");
    const max=Math.max(...all.map(r=>r[m]));
    const interval=[.01,.025,.05,.1,.25,.5,1,2,5,10,20].find(n=>n*4>max);
    const scale=4*interval;
    const ticks=Array.from({length:5},(_,i)=>'<span>'+Number((i*interval).toFixed(3))+(m==="gain"?"%":"")+'</span>').join("");
    el("bars").innerHTML=all.map(r=>{
      const width=(100*r[m]/scale).toFixed(5);
      return '<button class="bar" data-key="'+r.key+'" aria-pressed="'+(r.key===active)+'"><span>'+
        LABEL[r.key]+'</span><span class="track"><span class="mark" style="width:'+width+
        '%"></span></span><span>'+format(m,r[m])+'</span></button>';
    }).join("")+'<div class="axis"><div>'+ticks+'</div></div>';
    el("chartNote").textContent=DESCRIPTIONS[active]+". "+num(s.useful,1)+" useful rules and "+num(s.wins,1)+" improved designs per run.";
  }

  function drawBits(){
    const v=probe(a,b,masked);
    const strip=(key,value)=>'<div class="strip"><span class="key">'+key+'</span><div class="digits">'+
      value.toString(2).padStart(8,"0").split("").map((bit,i)=>
        '<button data-word="'+key+'" data-index="'+(7-i)+'" aria-label="Toggle '+key+' bit '+(7-i)+
        '" aria-pressed="'+(bit==="1")+'">'+bit+'</button>').join("")+'</div><span>'+value+'</span></div>';
    if(!el("bits").children.length)el("bits").innerHTML=strip("a",a)+strip("b",b);
    else for(const row of el("bits").children){
      const value=row.firstElementChild.textContent==="a"?a:b;
      row.lastElementChild.textContent=value;
      for(const bit of row.querySelectorAll("button")){
        const digit=(value>>>Number(bit.dataset.index))&1;
        bit.textContent=digit;
        bit.setAttribute("aria-pressed",String(digit===1));
      }
    }
    el("masked").setAttribute("aria-pressed",String(masked));
    el("direct").setAttribute("aria-pressed",String(!masked));
    el("equation").innerHTML='<span>'+a+' + '+v.t+' = '+v.add+'</span><span>'+a+' | '+v.t+' = '+v.union+'</span><strong class="'+
      (v.overlap?"miss":"pass")+'">'+(v.overlap?"Mismatch":"Equal")+'</strong>';
    el("guard").textContent=masked?
      "The second operand (~a & b) is "+v.t+". Masking clears the bits shared with a, so no carry can form.":
      v.overlap?"The operands share set bits (a & b = "+v.overlap+"). Dropping carries changes the result.":
                "These inputs happen to be disjoint. Setting both low bits to 1 will break the rule.";
  }

  function display(){
    const indexed=FITS.has(policy.value);
    seed.disabled=!indexed;
    if(!indexed){
      if(!seed.querySelector('[value="fixed"]'))seed.insertAdjacentHTML("beforeend",'<option value="fixed">Fixed</option>');
      seed.value="fixed";
    }else{
      const x=seed.querySelector('[value="fixed"]');
      if(x){x.remove();seed.value="11";}
    }
    const tag=idFor(policy.value,seed.value);
    const all=records(db,tag,cohort());
    const wins=all.filter(r=>r.status==="accept").length;
    const amount=mean(all.map(r=>r.pct));
    el("runNote").textContent=wins+" of "+all.length+" improved · "+num(amount,3)+"% mean area saved · "+num(db.budget[tag][1],2)+" discovery CPU s";
    visible=all.filter(r=>(!filter.value||(filter.value==="kept"?r.status!=="accept":r.status===filter.value))&&
        r.name.toLowerCase().includes(q.value.trim().toLowerCase()));
    visible.sort((x,y)=>{
      if(x[order]===null && y[order]!==null)return 1;
      if(y[order]===null && x[order]!==null)return -1;
      const d=order==="name"?x.name.localeCompare(y.name):x[order]-y[order];
      return d*(descending?-1:1)||x.name.localeCompare(y.name);
    });
    document.querySelectorAll("th [data-sort]").forEach(b=>{
      const chosen=b.dataset.sort===order;
      b.parentElement.setAttribute("aria-sort",chosen?(descending?"descending":"ascending"):"none");
      b.dataset.arrow=chosen?(descending?" ↓":" ↑"):"";
    });
    const pages=Math.max(1,Math.ceil(visible.length/size));
    page=Math.min(pages-1,Math.max(0,page));
    const first=page*size,end=Math.min(visible.length,first+size);
    el("rows").innerHTML=visible.slice(first,end).map(r=>{
      return '<tr><td><button data-case="'+r.id+'" class="case" title="'+escaped(r.name)+'">'+escaped(r.name)+'</button></td>'+
        '<td class="'+(r.status==="accept"?"pass":"muted")+'">'+keepReason[r.status]+'</td>'+
        '<td class="num" data-label="Original">'+num(r.before)+'</td><td class="num" data-label="Trial">'+num(r.after)+'</td>'+
        '<td class="num '+(r.cells?"pass":"")+'" data-label="Saved">'+num(r.pct,2)+'%</td>'+
        '<td class="num" data-label="CPU s">'+num(r.cpu,2)+'</td></tr>';
    }).join("")||'<tr><td colspan="6" class="empty">No circuits match these filters</td></tr>';
    el("range").textContent=(visible.length?first+1:0)+"–"+end+" of "+visible.length+" circuits";
    el("prev").disabled=page===0; el("next").disabled=page>=pages-1;el("download").disabled=!visible.length;
  }

  function showCase(id){
    const r=visible.find(v=>v.id===id),c=db.cases[id];
    const info=r.proof?db.steps[r.proof]:null;
    const tag=idFor(policy.value,seed.value);
    const runs=db.runs[tag].filter(row=>row[0]===id);
    el("subject").textContent=c.id;
    const code=body=>'<pre>'+escaped(body)+'</pre>';
    const link=(u,t)=>'<a class="proofLink" href="'+escaped(u)+'" target="_blank" rel="noopener">'+t+' ↗</a>';
    let text='<p>'+LABEL[policy.value]+' · '+(FITS.has(policy.value)?"Fit "+seed.value+" · ":"")+
      c.w+'-bit '+(c.signed?"signed":"unsigned")+' · Wrapping arithmetic</p>'+
      '<h3>Original design</h3>'+code(c.original.join("\n"))+link(c.url,"Source")+
      '<h3>'+keepReason[r.status]+'</h3>';
    if(info){
      text+=code(info.target.join("\n"))+'<p>'+escaped(info.expression)+'</p><p>Guard · '+escaped(info.guard)+'</p>'+
        code(info.mapping.join("\n"))+'<p>Rule, guard, whole design and emitted RTL proved</p>'+link(info.url,"Proof obligations");
    }else text+='<p>'+r.seen+' candidate matches · '+r.skipped+' inapplicable</p>';
    text+='<h3>Route checks</h3><div class="checkrow muted"><span>Seed</span><span>Cells</span><span>Max clock (MHz)</span></div>'+
      runs.map(([,s,x,y,xm,ym])=>'<div class="checkrow"><span>'+s+'</span><span>'+num(x)+' → '+num(y)+'</span><span>'+
        num(xm,1)+' → '+num(ym,1)+'</span></div>').join("")+
      '<p class="support">An arrow connects the original to the proposed implementation. A dash means that no measurement is available.</p>';
    el("evidence").innerHTML=text;
    el("detail").showModal();
  }
  function resetPage(){page=0;display();}
  el("bars").addEventListener("click",e=>{
    const button=e.target.closest("[data-key]");if(!button)return;
    active=button.dataset.key;policy.value=active;comparison();resetPage();
    el("bars").querySelector('[data-key="'+active+'"]').focus({preventScroll:true});
  });
  scope.onchange=()=>{if((scope.value==="followup")!==db.second)selectPanel();comparison();resetPage();};metric.onchange=comparison;
  el("bits").onclick=e=>{
    const k=e.target.closest("[data-word]");if(!k)return;
    const i=Number(k.dataset.index),word=k.dataset.word;
    if(word==="a")a^=1<<i;else b^=1<<i;
    drawBits();
    el("bits").querySelector('[data-word="'+word+'"][data-index="'+i+'"]').focus({preventScroll:true});
  };
  el("masked").onclick=()=>{masked=true;drawBits();};
  el("direct").onclick=()=>{masked=false;drawBits();};
  el("reset").onclick=()=>{a=173;b=85;masked=true;drawBits();};
  el("next").onclick=()=>{page++;display();};el("prev").onclick=()=>{page--;display();};
  policy.onchange=()=>{if(armsFor(db).includes(policy.value)){active=policy.value;comparison();}resetPage();};
  seed.onchange=filter.onchange=q.oninput=resetPage;
  el("rows").onclick=e=>{const b=e.target.closest("[data-case]");if(b)showCase(Number(b.dataset.case));};
  document.querySelectorAll("th button").forEach(btn=>btn.onclick=()=>{
    descending=order===btn.dataset.sort?!descending:btn.dataset.sort!=="name";
    order=btn.dataset.sort;resetPage();
  });
  el("download").onclick=()=>{
    const body=["policy,design,route_seed,status,before_cells,candidate_cells,saved_cells,gain_pct,cpu_s",
      ...visible.map(r=>[idFor(policy.value,seed.value),r.name,19,r.status,r.before,r.after,r.cells,r.pct.toFixed(10),r.cpu].join(","))];
    const file=URL.createObjectURL(new Blob([body.join("\r\n")+"\r\n"],{type:"text/csv"}));
    const a=document.createElement("a");a.href=file;a.download="traceforge-"+scope.value+"-"+idFor(policy.value,seed.value)+".csv";a.click();
    setTimeout(()=>URL.revokeObjectURL(file),1000);
  };
  comparison();drawBits();display();
}

if(typeof document!=="undefined"){
  try{
    const db=JSON.parse(document.getElementById("measurements").textContent);
    audit(db.primary);audit(db.followup);
    start(db);
  }catch(err){
    document.getElementById("finding").textContent="This report could not verify its data. Reopen the original release file.";
    document.querySelectorAll("button,input,select").forEach(c=>c.disabled=true);
    console.error(err);
  }
}
if(typeof module!=="undefined")module.exports={audit,records,score,probe,keepReason};
