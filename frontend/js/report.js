const get=id=>document.getElementById(id)
function tile(id,title,value){
 const box=document.createElement("section"),n=document.createElement("strong")
 n.textContent=value;box.append(n,title);get(id).append(box)
}
const pct=n=>(n*100).toFixed(1)+"%"
async function live(){
 const r=await fetch("/api/admin/metrics")
 if(!r.ok){get("live").hidden=true;return}
 const d=await r.json();get("live").hidden=false;get("metrics").replaceChildren()
 tile("metrics","Questions",d.requests);tile("metrics","Refusals",d.outcomes.refusal||0)
 tile("metrics","Errors",d.outcomes.error||0);tile("metrics","P95 latency",d.p95_ms==null?"—":d.p95_ms+" ms")
 get("usage").textContent="Remote tokens reported: "+d.reported_tokens+" · Local fallbacks: "+(d.providers.fallback||0)+" · Helpful votes on retained chats: "+d.retained_ratings.helpful+" / "+d.retained_ratings.total
}
get("refresh").onclick=live
async function show(){
 const d=await (await fetch("/evaluation.json")).json()
 const current=await (await fetch("/api/status")).json()
 get("trace-guide").hidden=!current.local_tracing
 get("date").textContent=d.passed+" of "+d.count+" passed · "+new Date(d.tested_at).toLocaleString()+" · "+d.snapshot.mode+" · "+d.snapshot.version+(d.snapshot.version!==current.version?" · Active snapshot has changed":"")
 for(const key of Object.keys(d.groups)){
   const rows=d.cases.filter(c=>c.group===key)
   tile("summary",key==="tables"?"Placement tables":key[0].toUpperCase()+key.slice(1),rows.filter(c=>c.passed).length+" / "+rows.length)
 }
 tile("quality","Recall @ 5",pct(d.recall_at_5));tile("quality","Precision @ 5",pct(d.precision_at_5));tile("quality","MRR @ 5",d.mrr_at_5.toFixed(3));tile("quality","Search P95",Math.round(d.p95_search_ms)+" ms")
 function render(){
  const f=get("filter").value
  get("cases").replaceChildren()
  for(const c of d.cases.filter(x=>!f||(f==="fail"?!x.passed:x.group===f))){
    const row=document.createElement("details"),title=document.createElement("summary"),body=document.createElement("p")
    title.textContent=(c.passed?"Pass":"Fail")+"  ·  "+c.question
    body.textContent=(c.source?"Expected page /"+c.source+" · "+c.expected.join(" · "):"Expected refusal")+(c.rank==null?"":" · Page rank "+(c.rank||"missing"))+" · "+c.ms+" ms "+c.excerpt
    row.append(title,body);get("cases").append(row)
  }
  if(!get("cases").children.length)get("cases").textContent="No matching checks."
 }
 get("filter").onchange=render;render()
 const me=await fetch("/api/auth/me");if(me.ok&&(await me.json()).user.admin)await live()
}
show().catch(()=>get("date").textContent="No report available. Run the offline evaluation.")
