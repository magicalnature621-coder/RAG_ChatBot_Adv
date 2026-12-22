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
    const params=new URLSearchParams(location.search)
    const [baseline,full,report]=await Promise.all([load("/ragas.json"),load("/ragas-groq.json").catch(()=>null),load("/ragas-sample.json").catch(()=>null)])
    const available=report?.items?.length===200&&report.trial?.total?.all?.final?.n===200&&
      report.judged?.total?.all?.attempted===200&&report.update?.total?.all?.after?.n===200&&
      ["faithfulness","correctness","relevancy"].every(k=>report.judged.total.all.metrics?.[k]?.n===200)&&
      ["run","benchmark","encoder","ragas"].every(k=>report.trial[k]===full?.[k]&&report.judged[k]===full?.[k]&&report.update[k]===full?.[k])
    const sample=available&&params.get("set")!=="full"
    const trial=sample?report.trial:full
    const data=sample?{...baseline,total:trial.total.all.local,pages:Object.fromEntries(
      Object.keys(trial.pages).map(k=>[k,baseline.pages[k]]))}:baseline
    if(available){
      const switcher=el("switch")
      switcher.hidden=false
      switcher.href=sample?"/report.html?set=full#ragas":"/report.html#ragas"
      switcher.textContent=sample?"View the 3,247-question run":"View the completed 200-question sample"
    }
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
    let judged=sample?report.judged:null,update=sample?report.update:null
    function selected(report){
      const part=page.value?report?.pages?.[page.value]:group.value?report?.groups?.[group.value]:report?.total
      return part?.[route.value]
    }
    const percent=x=>(100*x).toFixed(2)+"%"
    function showDelta(box,baseline,delta){
      const label=add(box,"p",delta===0?"No change":(delta>0?"+":"")+(100*delta).toFixed(2)+" pp")
      label.className="delta "+(delta>0?"gain":delta<0?"loss":"")
      add(label,"small"," · Previously "+percent(baseline))
    }
    function showRun(){
      const all=judged?.total?.all
      el("run").hidden=!all
      if(!all)return
      const {attempted,total}=all
      const stamp=new Date(judged.updated)
      const ago=Math.max(0,Math.floor((Date.now()-stamp)/1000))
      const missing=quality.reduce((n,[k])=>n+attempted-all.metrics[k].n,0)
      const state=attempted===total?(missing?"Needs review":"Complete"):
        judged.state==="paused"?"Paused":judged.state!=="running"?"Saved checkpoint":
        ago>180?"Waiting for a new checkpoint":"Running"
      el("overall").textContent=(sample?"Sample · ":"Full evaluation · ")+count(attempted)+" of "+count(total)+" checked ("+(attempted*100/total).toFixed(1)+"%)"
      el("bar").max=total
      el("bar").value=attempted
      el("heartbeat").textContent=state+" · Last result "+stamp.toLocaleTimeString()
      el("remaining").textContent=count(total-attempted)+" questions left · "+count(missing)+" missing metric scores"+
        (route.value==="groq"&&judged.total.groq?.attempted===judged.total.groq?.total&&attempted<total?
          ". Groq scores are complete. Choose All answers below to see the combined averages.":"")
    }
    function showQuality(){
      const panel=el("judge")
      panel.hidden=!paired
      if(!paired)return
      showRun()
      const slice=selected(judged),pair=selected(update)
      // A portable checkpoint can cover fewer cases than the live file.
      // Display differences only once the entire modified cohort is present.
      const compare=pair&&slice&&slice.total===pair.before.n&&
        quality.every(([k])=>slice.metrics[k].n>=pair.changed)&&
        (slice.attempted===slice.total||Date.parse(judged.updated)>=Date.parse(update.ready_at))
      el("changes").hidden=!compare
      el("title").textContent=compare?"Answer quality · After fixes":"Answer quality"
      if(compare)el("changes").textContent=count(pair.changed)+" changed responses or citations in this selection. "+
        "The comparison uses identical questions, references and judge settings. Unchanged answers share the same scores."
      const quotes=el("quote-check")
      quotes.hidden=!update?.quotes||!!page.value||!["","passage"].includes(group.value)||!["all","local"].includes(route.value)
      if(!quotes.hidden){
        const totals=k=>count(Object.values(update.quotes).reduce((s,v)=>s+v[k],0))
        quotes.textContent="Passage check · "+totals("exact")+" of "+totals("n")+" answers reproduce the cited excerpt. "+
          totals("adjacent")+" include the expected words next to the quote, on the requested side when specified. This checks quotation accuracy separately from relevancy."
      }
      if(sample&&!quotes.hidden){
        const passages=report.items.filter(r=>r.kind==="passage")
        const low=passages.filter(r=>r.after.relevancy<0.5).length
        quotes.textContent+=" "+low+" of "+passages.length+" passage answers scored below 50% relevancy. The judge can infer a question about the topic when the original request asks for an exact quote."
      }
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
      const live=!complete&&judged.state==="running"&&Date.now()-date.getTime()<180000
      const state=complete?"Complete":!attempted?"Awaiting scores":attempted===total?"Missing scores":"Partial results"
      el("progress").textContent=state+" · "+count(attempted)+" of "+count(total)+" checked · "+route.selectedOptions[0].text
      el("updated").textContent=complete?"All selected answers scored":(live?"Updating every 15 seconds":judged.state==="paused"?"Paused":"Saved results")+" · "+date.toLocaleString()
      for(const [key,title,help] of quality){
        const {n,mean}=slice.metrics[key]
        const box=add(boxes,"section")
        add(box,"h4",title)
        const delta=compare&&n?pair.shift[key]/n:0
        const value=mean+delta
        add(box,"strong",n?percent(value):"—")
        if(compare&&n)showDelta(box,mean,delta)
        if(n){
          const bar=add(box,"progress")
          bar.max=1
          bar.value=Math.max(0,value)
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
      if(matches(next)){
        if(update&&["answers","model","digest"].some(k=>update[k]!==next[k]))update=null
        judged=next
      }
      if(!update&&judged){
        const candidate=await load("/ragas-update.json").catch(()=>null)
        if(candidate&&["protocol","strictness","run","benchmark","ragas","encoder","answers","model","digest"].every(k=>candidate[k]===judged[k])){
          update=candidate
          el("mix").append(" Final verification · "+candidate.live+" new calls and "+candidate.replay+
            " cached completions. Validation fallbacks · "+candidate.fallback+". Filters use the original answer source for paired comparisons.")
          render()
        }
      }
      showQuality()
      if(judged?.state!=="finished")setTimeout(refreshQuality,15000)
    }
    function compare(slice,pair){
      const columns=paired?["Metric","Previous local","First run","After fixes","Change vs local"]:["Metric","Original","Local"]
      if(pair)columns.splice(3,2,"Previous Groq pipeline","Updated pipeline","Change vs previous")
      el("head").replaceChildren()
      for(const title of columns)add(el("head"),"th",title).scope="col"
      el("deltas").replaceChildren()
      for(const [key,label] of [...metrics,["missing_source","Missing required page"],["missing_fact","Missing answer phrase"],["missing_evidence","Missing evidence"]]){
        const tr=add(el("deltas"),"tr")
        add(tr,"td",label)
        for(const row of pair?[slice.local,slice.trial,slice.final,pair.after]:paired?[slice.local,slice.trial,slice.final]:[data.before,data.total]){
          add(tr,"td",format(key,row[key]))
        }
        if(paired){
          const a=pair?slice.final[key]:slice.local[key],b=pair?pair.after[key]:slice.final[key]
          const cell=add(tr,"td",change(key,a,b))
          if(a!==b)cell.className=(key.startsWith("missing")?b<a:b>a)?"gain":"loss"
        }
      }
      el("caption").textContent=paired?
        "Each column uses the same "+count(slice.final.n)+" question IDs. Changes in percentages are in percentage points (pp). Similarity uses a 0 to 1 scale.":
        "Original and updated local scores for the full set."
    }
    const order=el("order")
    if(sample){
      for(const [key,title] of [...quality,...metrics]){
        add(order,"option",title+" · lowest first").value=key
      }
      order.onchange=individual
    }
    function individual(){
      if(!sample)return
      el("individual").hidden=false
      const rows=report.items.filter(r=>(!group.value||group.value===r.kind)&&(!page.value||page.value===r.slug)&&
        (route.value==="all"||route.value===r.provider))
      if(order.value)rows.sort((a,b)=>a.after[order.value]-b.after[order.value]||a.id-b.id)
      el("list-label").textContent="Scores for each question ("+count(rows.length)+")"
      const body=el("individual-rows")
      body.replaceChildren()
      for(const item of rows){
        const row=add(body,"tr")
        add(row,"td","#"+item.id+" · "+item.slug)
        add(row,"td",item.provider==="groq"?"Groq":"Local")
        for(const [key] of [...quality,...metrics]){
          const cell=add(row,"td",key==="similarity"?item.after[key].toFixed(5):percent(item.after[key]))
          if(item.before[key]!==item.after[key])add(cell,"small","Was "+(key==="similarity"?item.before[key].toFixed(5):percent(item.before[key])))
        }
      }
    }
    function render(){
      const label=page.value||group.selectedOptions[0].text
      const subset=paired&&(trial.pages[page.value]||trial.groups[group.value]||trial.total)
      if(paired){
        for(const opt of route.options)opt.disabled=!subset[opt.value]
        if(!subset[route.value])route.value="all"
      }
      const slice=paired&&subset[route.value]
      const pair=selected(update)
      const row=paired?(pair?.after||slice.final):data.pages[page.value]||data.groups[group.value]||data.total
      el("count").textContent=count(row.n)+(row.n===1?" question":" questions")+(group.value||page.value?" · "+label:"")+
        (paired?" · "+route.selectedOptions[0].text:"")
      showQuality()
      individual()
      el("scores").replaceChildren()
      for(const [key,title] of metrics){
        const box=add(el("scores"),"section")
        add(box,"strong",format(key,row[key]))
        box.append(title)
      }
      el("gaps").textContent=row.missing_source+" missing required pages · "+row.extra_source+
        " with additional citations · "+row.missing_fact+" missing expected answer phrases · "+row.missing_evidence+" missing evidence"
      el("comparison").hidden=!paired&&(!data.before||!!page.value||!!group.value)
      if(!el("comparison").hidden)compare(slice,pair)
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
        " rejected drafts. Previous Groq run · "+trial.replayed+" previously recorded model responses rechecked against the same prompts and "+
        trial.live+" new calls. Quoted excerpts, directory records and link lists are returned directly. A fallback counts as a local answer."
      if(sample){
        el("method").textContent="This fixed sample includes all 67 Groq answers and 133 local answers across 93 pages. The 200 questions cover 73 direct requests, 47 short-page checks and 80 passage checks."
        el("mix").textContent="The local sample uses random seed 42, with 33 direct answers, 20 short-page answers and one quote from each of 80 distinct pages. Groq is overrepresented relative to the full benchmark. Scores apply to these 200 questions only."
      }
      for(const id of ["method","route-label","mix"])el(id).hidden=false
    }
    if(paired&&new URLSearchParams(location.search).get("source")==="groq")route.value="groq"
    group.onchange=pages
    page.onchange=render
    route.onchange=render
    pages()
    el("content").hidden=false
    el("status").textContent="RAGAS "+data.ragas+" · "+count(data.total.n)+" questions across "+Object.keys(data.pages).length+" pages · "+
      (paired?"Groq + local":"Local")+" · "+new Date(sample?judged.updated:paired?trial.run:data.run).toLocaleString()
    if(trial&&!paired)el("status").append(" · Groq comparison unavailable for this snapshot.")
    if(paired&&!sample)void refreshQuality()
    const site=await load("/site-evaluation.json").catch(()=>null)
    if(site&&site.version!==data.version)el("status").append(" · The site snapshot has changed since this run.")
  }catch{
    el("status").textContent="No complete RAGAS report is available for this installation."
  }
})()
