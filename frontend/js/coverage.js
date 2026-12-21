"use strict"
const byId = id => document.getElementById(id)
function add(parent,tag,text){
  const el=document.createElement(tag)
  if(text!==undefined)el.textContent=text
  parent.append(el)
  return el
}
function display(report){
  byId("run").textContent="Saved run · "+new Date(report.run).toLocaleString()+" · Snapshot "+report.version
  if(report.audit){
    const a=report.audit
    byId("run").after(Object.assign(document.createElement("p"),{textContent:"Directory checks · "+a.faculty+"/"+a.total_faculty+" faculty records · "+a.residences+"/"+a.total_residences+" residence assignments · Chief warden "+(a.chief?"verified":"failed")}))
  }
  const total=key=>report.pages.reduce((a,b)=>a+b[key],0)
  const n=total("count")
  for(const [key,value] of [["Distinct pages",report.indexed],["Questions",n],["Retrieval",total("retrieved")+"/"+n],["Answer",total("generated")+"/"+n]]){
    const box=add(byId("totals"),"section")
    add(box,"strong",value)
    add(box,"span",key)
  }
  function render(){
    const text=byId("filter").value.toLowerCase().trim()
    const mode=byId("mode").value
    const body=byId("pages")
    body.replaceChildren()
    let passed=0,count=0
    for(const page of report.pages){
      if(!page.slug.toLowerCase().includes(text))continue
      if(mode==="miss"?page.passed===page.count:mode&&page.kind!==mode)continue
      const tr=add(body,"tr"),td=add(tr,"td")
      const a=add(td,"a",page.slug)
      if(/^https:\/\/(?:(?:mtech|phd|imtech|emtech)\.)?iiitkottayam\.ac\.in\//.test(page.url))a.href=page.url
      a.target="_blank"
      a.rel="noopener noreferrer"
      add(td,"small",page.kind)
      for(const key of ["retrieved","generated","passed"]){
        const cell=add(tr,"td",page[key]+"/"+page.count)
        if(page[key]<page.count)cell.className="miss"
      }
      passed+=page.passed
      count+=page.count
    }
    byId("count").textContent=body.children.length+" pages · "+passed+" of "+count+" questions passed both checks"
  }
  byId("skipped").textContent=Object.keys(report.issues).length+" routes excluded from "+report.discovered+" discovered"
  for(const [route,reason] of Object.entries(report.issues))add(byId("issues"),"li",route+" — "+reason)
  byId("filter").oninput=render
  byId("mode").onchange=render
  render()
}
fetch("/site-evaluation.json").then(r=>r.json()).then(display).catch(()=>{byId("run").textContent="Saved report unavailable."})
