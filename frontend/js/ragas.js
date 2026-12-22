"use strict";
(async function () {
  const el=id=>document.getElementById("ragas-"+id)
  const metrics=[
    ["precision","Context precision"], ["recall","Context recall"],
    ["similarity","Semantic similarity"], ["presence","Exact phrase coverage"],
    ["evidence","Evidence coverage"]
  ]
  function add(parent,tag,text=""){
    const child=document.createElement(tag)
    child.textContent=text
    parent.append(child)
    return child
  }
  const count=n=>n.toLocaleString("en-US")
  const format=(k,v)=>k.startsWith("missing")?count(v):k==="similarity"?v.toFixed(5):(v*100).toFixed(3)+"%"
  function change(k,a,b){
    const d=b-a
    if(k.startsWith("missing"))return (d>0?"+":"")+d
    return (d>0?"+":"")+(k==="similarity"?d.toFixed(5):(d*100).toFixed(3)+" pp")
  }
  async function load(url){
    const res=await fetch(url,{cache:"no-store"})
    return res.ok?res.json():null
  }
  try{
    const [data,trial]=await Promise.all([load("/ragas.json"),load("/ragas-groq.json").catch(()=>null)])
    if(!data)throw Error("Missing evaluation")
    const paired=trial&&["benchmark","version","encoder","ragas"].every(k=>trial[k]===data[k])&&
      trial.previous_run===data.run&&trial.total.all.final.n===data.total.n
    const group=el("group"),page=el("page"),route=el("route")
    const amount=(slice,k)=>slice[k]?.final.n||0
    const quality=[
      ["faithfulness","Faithfulness","How much of the answer do the cited excerpts support?"],
      ["correctness","Answer correctness","How closely does the answer match the reference facts and meaning?"],
      ["relevancy","Answer relevancy","How closely does a question inferred from the answer match the original?"]
    ]
    let judged
    function showQuality(){
      const panel=el("judge")
      panel.hidden=!paired
      if(!paired)return
      const selection=page.value?judged?.pages?.[page.value]:group.value?judged?.groups?.[group.value]:judged?.total
      const slice=selection?.[route.value]
      const boxes=el("quality")
      boxes.replaceChildren()
      el("judge").querySelector(".judge-note").hidden=!slice?.attempted
      if(!slice){
        el("progress").textContent="No judge scores available for this selection."
        el("updated").textContent=""
        return
      }
      const {attempted,total}=slice
      const complete=quality.every(([k])=>slice.metrics[k].n===total)
      const date=new Date(judged.updated)
      const live=judged.state==="running"&&Date.now()-date.getTime()<180000
      const state=complete?"Complete":!attempted?"Awaiting scores":attempted===total?"Missing scores":"Partial results"
      el("progress").textContent=state+" · "+count(attempted)+" of "+count(total)+" checked · "+route.selectedOptions[0].text
      el("updated").textContent=(live?"Updating every 15 seconds":judged.state==="paused"?"Paused":"Saved results")+" · "+date.toLocaleString()
      for(const [key,title,help] of quality){
        const {n,mean}=slice.metrics[key]
        const box=add(boxes,"section")
        add(box,"h4",title)
        add(box,"strong",n?(100*mean).toFixed(2)+"%":"—")
        if(n){
          const bar=add(box,"progress")
          bar.max=1
          bar.value=Math.max(0,mean)
          bar.setAttribute("aria-hidden","true")
        }
        add(box,"small",count(n)+" of "+count(total)+" scored"+(n<attempted?" · "+count(attempted-n)+" missing":""))
        add(box,"p",help)
      }
    }
    async function refreshQuality(){
      const matches=j=>j&&j.protocol==="verbatim-2"&&j.strictness===1&&
        ["run","benchmark","ragas","encoder"].every(k=>j[k]===trial[k])&&j.total?.all?.total===trial.total.all.final.n
      let next=await load("/ragas-judge-live.json").catch(()=>null)
      if(!matches(next)&&!judged)next=await load("/ragas-judge.json").catch(()=>null)
      if(matches(next))judged=next
      showQuality()
      if(judged?.state!=="finished")setTimeout(refreshQuality,15000)
    }
    function compare(slice){
      const columns=paired?["Metric","Previous local","First run","After fixes","Change vs local"]:["Metric","Original","Local"]
      el("head").replaceChildren()
      for(const title of columns)add(el("head"),"th",title).scope="col"
      el("deltas").replaceChildren()
      for(const [key,label] of [...metrics,["missing_source","Missing required page"],["missing_fact","Missing answer phrase"],["missing_evidence","Missing evidence"]]){
        const tr=add(el("deltas"),"tr")
        add(tr,"td",label)
        for(const row of paired?[slice.local,slice.trial,slice.final]:[data.before,data.total]){
          add(tr,"td",format(key,row[key]))
        }
        if(paired){
          const a=slice.local[key],b=slice.final[key]
          const cell=add(tr,"td",change(key,a,b))
          if(a!==b)cell.className=(key.startsWith("missing")?b<a:b>a)?"gain":"loss"
        }
      }
      el("caption").textContent=paired?
        "Each column uses the same "+count(slice.final.n)+" question IDs. Changes in percentages are in percentage points (pp). Similarity uses a 0 to 1 scale.":
        "Original and updated local scores for the full set."
    }
    function render(){
      const label=page.value||group.selectedOptions[0].text
      const subset=paired&&(trial.pages[page.value]||trial.groups[group.value]||trial.total)
      if(paired){
        for(const opt of route.options)opt.disabled=!subset[opt.value]
        if(!subset[route.value])route.value="all"
      }
      const slice=paired&&subset[route.value]
      const row=paired?slice.final:data.pages[page.value]||data.groups[group.value]||data.total
      el("count").textContent=count(row.n)+(row.n===1?" question":" questions")+(group.value||page.value?" · "+label:"")+
        (paired?" · "+route.selectedOptions[0].text:"")
      showQuality()
      el("scores").replaceChildren()
      for(const [key,title] of metrics){
        const box=add(el("scores"),"section")
        add(box,"strong",format(key,row[key]))
        box.append(title)
      }
      el("gaps").textContent=row.missing_source+" missing required pages · "+row.extra_source+
        " with additional citations · "+row.missing_fact+" missing expected answer phrases · "+row.missing_evidence+" missing evidence"
      el("comparison").hidden=!paired&&(!data.before||!!page.value||!!group.value)
      if(!el("comparison").hidden)compare(slice)
    }
    function pages(){
      page.replaceChildren()
      add(page,"option","All pages").value=""
      for(const [name,row] of Object.entries(data.pages)){
        if(!group.value||row.kind===group.value)add(page,"option",name).value=name
      }
      render()
    }
    if(paired){
      const t=trial.total
      el("method").textContent="Groq GPT-OSS-120B generated "+count(amount(t,"groq"))+" answers. CampusBot handled "+
        count(amount(t,"local"))+" locally by design. Validation fallbacks · "+count(amount(t,"fallback"))+
        ". Choose “Generated by Groq” to compare only model answers."
      el("mix").textContent="First run · "+trial.initial_generated+" Groq answers and "+trial.initial_rejected+
        " rejected drafts. Final run · "+trial.replayed+" previously recorded model responses rechecked against the same prompts and "+
        trial.live+" new calls. Quoted excerpts, directory records and link lists are returned directly. A fallback counts as a local answer."
      for(const id of ["method","route-label","mix"])el(id).hidden=false
    }
    if(paired&&new URLSearchParams(location.search).get("source")==="groq")route.value="groq"
    group.onchange=pages
    page.onchange=render
    route.onchange=render
    pages()
    el("content").hidden=false
    el("status").textContent="RAGAS "+data.ragas+" · "+count(data.total.n)+" questions across "+Object.keys(data.pages).length+" pages · "+
      (paired?"Groq + local":"Local")+" · "+new Date(paired?trial.run:data.run).toLocaleString()
    if(trial&&!paired)el("status").append(" · Groq comparison unavailable for this snapshot.")
    if(paired)void refreshQuality()
    const site=await load("/site-evaluation.json").catch(()=>null)
    if(site&&site.version!==data.version)el("status").append(" · The site snapshot has changed since this run.")
  }catch{
    el("status").textContent="No complete RAGAS report is available for this installation."
  }
})()
