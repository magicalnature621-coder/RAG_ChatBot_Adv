"use strict";
(async function () {
  const el=id=>document.getElementById("ragas-"+id)
  const metrics=[
    ["precision","Context precision"],
    ["recall","Context recall"],
    ["similarity","Semantic similarity"],
    ["presence","Answer fact coverage"],
    ["evidence","Evidence coverage"]
  ]
  function add(parent,tag,text=""){
    const child=document.createElement(tag)
    child.textContent=text
    parent.append(child)
    return child
  }
  const format=(k,v)=>k==="similarity"?v.toFixed(3):(v*100).toFixed(2)+"%"
  try{
    const res=await fetch("/ragas.json",{cache:"no-store"})
    if(!res.ok)throw Error("No saved RAGAS run")
    const data=await res.json()
    const group=el("group"),page=el("page")
    function render(){
      const row=data.pages[page.value]||data.groups[group.value]||data.total
      el("count").textContent=row.n.toLocaleString()+" questions · "+(page.value||group.selectedOptions[0].text)
      el("scores").replaceChildren()
      for(const [key,label] of metrics){
        const box=add(el("scores"),"section")
        add(box,"strong",format(key,row[key]))
        box.append(label)
      }
      el("gaps").textContent=row.missing_source+" missing required pages · "+row.extra_source+" with additional citations · "+row.missing_fact+" with missing answer facts · "+row.missing_evidence+" with missing evidence"
    }
    function pages(){
      page.replaceChildren()
      add(page,"option","All pages").value=""
      for(const [name,row] of Object.entries(data.pages)){
        if(!group.value||row.kind===group.value)add(page,"option",name).value=name
      }
      render()
    }
    group.onchange=pages
    page.onchange=render
    pages()
    if(data.before){
      for(const [key,label] of [...metrics,["missing_evidence","Questions missing evidence"]]){
        const tr=add(el("deltas"),"tr")
        add(tr,"td",label)
        for(const row of [data.before,data.total])add(tr,"td",key==="missing_evidence"?row[key]:format(key,row[key]))
      }
      el("comparison").hidden=false
    }
    el("content").hidden=false
    el("status").textContent="RAGAS "+data.ragas+" · "+data.total.n.toLocaleString()+" questions across "+Object.keys(data.pages).length+" pages · Local MiniLM · "+new Date(data.run).toLocaleString()
    const site=await fetch("/site-evaluation.json").then(r=>r.ok?r.json():null).catch(()=>null)
    if(site&&site.version!==data.version)el("status").append(" · The site snapshot has changed since this run.")
  }catch{
    el("status").textContent="No complete RAGAS report is available for this installation."
  }
})()
