"use strict";
const $=id=>document.getElementById(id)
const paths={
 book:"M2 4q5-2 10 1 5-3 10-1v16q-5-2-10 1-5-3-10-1zM12 5v16",
 chart:"M4 3v17h17M9 15v-4m5 4V6m5 9V9",user:"M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 7 0 0 1 16 0",
 lock:"M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 4v3",
 menu:"M3 6h18M3 12h18M3 18h18",rotate:"M20 6v5h-5M4 18v-5h5m11-2a8 8 0 0 0-15-3m-1 5a8 8 0 0 0 15 3",
 mic:"M9 6a3 3 0 0 1 6 0v6a3 3 0 1 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1m-7 8v3",up:"M12 20V4M5 11l7-7 7 7",
 arrow:"M5 19 19 5M6 5h13v13",cap:"M2 9l10-5 10 5-10 5zM6 11v6q6 4 12 0v-6m4-2v8",
 home:"M2 11 12 3l10 8m-17-2v12h14V9M10 21v-7h4v7",
 wallet:"M4 7h16v13H4a2 2 0 0 1-2-2V7l15-4v4M20 12h-5v4h5",
 brief:"M2 7h20v14H2zM8 7V4h8v3M2 12q10 4 20 0M12 12v3",
 stop:"M6 6h12v12H6z",trash:"M4 6h16M9 3h6M6 6l1 15h10l1-15M10 10v7m4-7v7"
}
function icon(key){
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg")
 for(const [k,v] of Object.entries({viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":1.8,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true"}))svg.setAttribute(k,v)
 const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",paths[key]);svg.append(path);return svg
}
document.querySelectorAll("i[data-icon]").forEach(i=>i.append(icon(i.dataset.icon)))
const el=(tag,text,cls)=>{const e=document.createElement(tag);e.textContent=text||"";if(cls)e.className=cls;return e}
const button=(label,action,cls)=>{const b=el("button",label,cls);b.type="button";b.onclick=()=>run(action);return b}
const say=text=>$("notice").textContent=text
let user=null,sid=null,busy=null,stats,idea=0,lastQ="",pageOffset=0
async function run(fn){
 try{await fn()}catch(e){
   if(e.name==="AbortError"){say("Stopped waiting. The answer may still be saved.");return}
   if(e.status===401){user=null;reset();await list()}
   if($("dialog").open){$("panel").querySelector(".error")?.remove();$("panel").append(el("p",e.message,"danger error"))}
   else say(e.message)
 }
}
async function api(path,method="GET",data,stream=false){
 const headers={"X-Campus-Request":"1","Content-Type":"application/json"}
 if(stream)headers.Accept="application/x-ndjson"
 const r=await fetch("/api/"+path,{method,headers,body:data?JSON.stringify(data):undefined,signal:stream?busy.signal:undefined})
 if(!r.ok){const text=(await r.json().catch(()=>({}))).detail;throw Object.assign(new Error(text||"Please try again later."),{status:r.status})}
 if(!stream)return r.json()
 const reader=r.body.pipeThrough(new TextDecoderStream()).getReader()
 let pending=""
 for(;;){
   const {value,done}=await reader.read();if(done)break
   pending+=value
   const lines=pending.split("\n");pending=lines.pop()
   for(const line of lines){const item=JSON.parse(line);if(item.progress)say(item.progress);else if(item.detail)throw new Error(item.detail);else return item}
 }
 throw new Error("The connection closed before the answer arrived.")
}
function menu(show){$("rail").classList.toggle("open",show);$("scrim").hidden=!show}
$("toggle").onclick=()=>menu(true)
$("closeRail").onclick=$("scrim").onclick=()=>menu(false)
$("close").onclick=()=>$("dialog").close()
function modal(title,...content){
 menu(false);$("panel").replaceChildren(el("h2",title),...content)
 if(!$("dialog").open)$("dialog").showModal()
}
function confirmAction(text,action){
 modal("Are you sure?",el("p",text),button("Cancel",()=>$("dialog").close()),button("Delete permanently",async()=>{await action();$("dialog").close()},"danger"))
}
function authForm(register){
 const f=el("form"),name=el("input"),pass=el("input")
 name.autocomplete="username";name.required=true;name.maxLength=32
 pass.type="password";pass.required=true;pass.minLength=12;pass.maxLength=128;pass.autocomplete=register?"new-password":"current-password"
 for(const [title,input] of [["Username",name],["Password · 12+ characters",pass]]){const l=el("label",title);l.append(input);f.append(l)}
 const submit=el("button",register?"Create account":"Sign in","primary")
 f.append(submit)
 f.onsubmit=e=>{e.preventDefault();run(async()=>{
    user=(await api("auth/"+(register?"register":"login"),"POST",{username:name.value,password:pass.value})).user
    $("dialog").close();reset();await list()
 })}
 modal(register?"Create an account":"Welcome back",el("p","Guest conversations stay separate when you sign in. For account recovery, contact your campus operator."),f,button(register?"Sign in instead":"Create an account",()=>authForm(!register)))
}
$("profile").onclick=()=>{
 if(!user)return authForm(false)
 const end=async(remove=false)=>{await api(remove?"account":"auth/logout",remove?"DELETE":"POST");user=null;$("dialog").close();reset();await list()}
 modal(user.username,el("p",user.guest?"This guest session lasts up to 12 hours. Signing out ends access.":"Your chats are private to your account."),
   ...(user.guest?[button("Sign in",()=>authForm(false),"primary")]:[]),
   button("Sign out",()=>end()),button(user.guest?"Delete guest data":"Delete account",()=>confirmAction("Your account and all of its conversations will be removed.",()=>end(true)),"danger"))
}
$("privacy").onclick=()=>modal("Your privacy",el("p","Sending your first question starts an isolated guest session. Chats are stored on this server. Guests expire after 12 hours. Registered chats are removed after 30 days of inactivity during maintenance."),
 el("p","Avoid personal details. If a remote model is enabled it may receive your question and relevant excerpts. Voice dictation may use your browser’s speech service."),
 ...(stats?.local_tracing?[el("p","Local Langfuse records each new question, answer and retrieved excerpts for debugging. Common contact details and secrets are masked. Langfuse stores traces separately until an owner deletes them. Deleting a chat does not remove its traces.")]:[]),
 el("p","Delete a chat from the sidebar, or remove your account using the profile menu."))
function library(){
 if(!stats)return
 modal("Knowledge base",el("p","IIIT Kottayam • Snapshot from "+stats.asof),
 el("p",stats.total_chunks+" excerpts from "+stats.total_documents+" pages, plus the faculty directory and placement tables."),
 el("p",stats.catalogue+" searchable site views · "+stats.faculty+" faculty records, including former staff"),
 el("p","Placement years   "+stats.years.join(", ")),
 el("p","Search   "+stats.mode+" · Model   "+stats.provider),
 el("p","Snapshot   "+stats.version))
}
$("library").onclick=$("model").onclick=library
function reset(){
 if(busy)busy.abort()
 sid=null;lastQ="";menu(false);$("chat").replaceChildren();$("home").hidden=false;say("");$("input").value="";resize()
}
$("new").onclick=()=>{reset();run(()=>list());$("input").focus()}
async function list(offset=0){
 $("name").textContent=user?(user.guest?"Guest · Sign in":user.username):"Sign in"
 const target=$("sessions")
 if(!user){target.replaceChildren(el("p","Your chats will appear here."));return}
 const rows=(await api("sessions?offset="+offset)).sessions
 if(!offset)target.replaceChildren()
 $("more")?.remove()
 if(!rows.length&&!offset)target.append(el("p","No conversations yet."))
 for(const s of rows){
    const row=el("div",null,"session"+(s.id===sid?" active":""))
    const open=button(s.title,()=>openChat(s.id))
    const del=button("",()=>confirmAction("Remove this conversation and its messages?",async()=>{
      await api("sessions/"+s.id,"DELETE")
      if(s.id===sid)reset()
      await list()
    }))
    del.append(icon("trash"));del.setAttribute("aria-label","Delete "+s.title)
    row.append(open,del);target.append(row)
 }
 if(rows.length===50){const more=button("Older chats",()=>list(offset+50));more.id="more";target.append(more)}
}
async function openChat(id,older=false){
 if(!older){reset();sid=id;pageOffset=0;$("home").hidden=true}
 const data=await api("sessions/"+id+"?offset="+pageOffset)
 if(sid!==id)return
 const frag=document.createDocumentFragment()
 $("earlier")?.remove()
 if(data.messages.length===50){const b=button("Earlier messages",()=>openChat(id,true));b.id="earlier";frag.append(b)}
 const latest=lastQ;for(const m of data.messages)frag.append(render(m));if(older)lastQ=latest
 $("chat").prepend(frag);pageOffset+=data.messages.length
 if(!older){down();await list()}
}
function down(){const a=$("chat").lastElementChild
 if(a?.tagName==="ARTICLE" && a.offsetHeight>$("scroll").clientHeight*.7)a.scrollIntoView({block:"start"})
 else $("scroll").scrollTop=$("scroll").scrollHeight}
// Quoted results preserve the original excerpt for copying and citations.
// Emphasize the requested location without interpolating query text as HTML.
function excerpt(content,question,source){
 const out=el("p",content)
 if(!source||content!==source.snippet+" [1]")return out
 const quote=question.match(/["“]([^"”]{2,150})["”]/u)
 if(!quote)return out
 const words=s=>Array.from(s.matchAll(/[\p{L}\p{M}\p{N}_]+/gu))
 const find=words(quote[1]).map(m=>m[0].toLowerCase())
 const text=words(source.snippet)
 if(!find.length)return out
 const side=question.slice(0,quote.index).match(/\b(before|after)\s*$/i)?.[1].toLowerCase()
 let start=0
 for(let i=0;i+find.length<=text.length;i++){
   if(!find.every((w,j)=>text[i+j][0].toLowerCase()===w))continue
   const end=i+find.length
   const left=side==="before"?Math.max(0,i-8):side==="after"?end:i
   const right=side==="before"?i:side==="after"?Math.min(end+8,text.length):end
   if(left>=right||text[left].index<start)continue
   const a=text[left].index,b=text[right-1].index+text[right-1][0].length
   if(!start)out.replaceChildren()
   out.append(content.slice(start,a),el("mark",content.slice(a,b)))
   start=b
   i=end-1
 }
 if(start)out.append(content.slice(start))
 return out
}
function render(m){
 if(m.role==="user"){lastQ=m.content;return el("div",m.content,"question")}
 const question=lastQ
 const item=el("article"),brand=el("strong","CampusBot"),logo=el("img")
 logo.src="/mark.svg";logo.width=29;logo.height=29;logo.alt="";brand.prepend(logo)
 item.append(brand)
 if(m.content.includes("Cabin · ")&&m.content.includes("Email · ")){
    const [title,...entries]=m.content.split("\n\n")
    item.append(el("p",title))
    const wrap=el("div",null,"directory"),cards=[]
    let heading=""
    for(let row of entries){
       const parts=row.split("\n")
       if(/^(Boys|Girls) — /.test(parts[0]))heading=parts.shift()
       const card=el("section",null,"person")
       if(heading)card.append(el("small",heading))
       card.append(el("h3",parts.shift()))
       for(const line of parts)card.append(el("div",line))
       cards.push(card);wrap.append(card)
    }
    if(cards.length>3){
      const search=el("input",null,"filter")
      search.type="search";search.placeholder="Filter by name, hostel, role or cabin";search.setAttribute("aria-label",search.placeholder)
      const count=el("small",cards.length+" records")
      search.oninput=()=>{let total=0;for(const c of cards){c.hidden=!c.textContent.toLowerCase().includes(search.value.trim().toLowerCase());if(!c.hidden)total++}count.textContent=total+" of "+cards.length+" records"}
      item.append(search,count)
    }
    item.append(wrap)
 }else item.append(excerpt(m.content,question,m.sources?.[0]))
 for(const [i,s] of (m.sources||[]).entries()){
    if(!/^https:\/\/(?:(?:mtech|phd|imtech|emtech)\.)?iiitkottayam\.ac\.in\//.test(s.url))continue
    const card=el("details"),link=el("a","Open institute source ↗")
    link.href=s.url;link.target="_blank";link.rel="noopener noreferrer"
    card.append(el("summary","["+(i+1)+"]  "+s.title),el("p",s.snippet),link)
    item.append(card)
 }
 const actions=el("div",null,"actions"),status=el("span")
 async function vote(helpful){await api("ratings/"+m.id,"POST",{helpful});status.textContent="Feedback saved"}
 actions.append(button("Helpful",()=>vote(true)),button("Not helpful",()=>vote(false)),button("Copy",async()=>{await navigator.clipboard.writeText(m.content);status.textContent="Copied"}),button("Ask again",()=>send(question)),status)
 if(stats?.local_tracing && /^[a-f0-9]{32}$/.test(m.trace_id)){
    const trace=el("a","View trace ↗","trace-link")
    trace.href="http://127.0.0.1:3000/project/campusbot/traces/"+m.trace_id
    trace.target="_blank";trace.rel="noopener noreferrer"
    trace.title="Open this question’s retrieval and generation in local Langfuse"
    actions.append(trace)
 }
 item.append(actions);return item
}
async function send(text){
 if(busy||!text.trim())return
 busy=new AbortController()
 const control=busy
 $("home").hidden=true;$("input").value="";resize();$("send").replaceChildren(icon("stop"));$("send").setAttribute("aria-label","Stop waiting")
 $("chat").append(render({role:"user",content:text}));down();say("Looking for evidence…")
 try{
   if(!stats)say("Loading campus search. Your question is waiting…")
   await startup
   if(control.signal.aborted)return
   if(!user)user=(await api("auth/guest","POST")).user
   if(control.signal.aborted)return
   if(!sid)sid=(await api("sessions","POST",{})).session.id
   const result=await api("sessions/"+sid+"/message","POST",{content:text},true)
   if(!control.signal.aborted){
     $("chat").append(render(result.message));down()
     say(result.provider==="fallback"?"Using a local answer because a verified remote answer was unavailable.":result.provider==="groq"?"Answered with Groq":"")
   }
 }finally{
   busy=null;$("send").replaceChildren(icon("up"));$("send").setAttribute("aria-label","Send question")
   await list()
 }
}
const groups=[
 [["cap","Which B.Tech branches are offered?"],["brief","What was the highest placement package?"],["home","What are the hostel names and wardens?"],["wallet","How much is B.Tech tuition?"]],
 [["cap","Which courses are offered in M.Tech and PhD?"],["brief","Compare placement CTC across years"],["home","What is the campus internet speed?"],["book","List faculty names, cabins and contacts"]]
]
function ideas(){
 $("suggestions").replaceChildren(...groups[idea].map(([key,q])=>{const b=button(q,()=>send(q)),box=el("i");box.append(icon(key));b.prepend(box);b.append(icon("arrow"));return b}))
}
$("shuffle").onclick=()=>{idea=1-idea;ideas()}
function resize(){$("input").rows=Math.min(6,Math.max(1,$("input").value.split("\n").length,Math.ceil($("input").value.length/74)))}
$("input").oninput=resize
$("input").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!busy)run(()=>send($("input").value.trim()))}}
$("send").onclick=e=>{if(busy){e.preventDefault();busy.abort()}}
$("composer").onsubmit=e=>{e.preventDefault();run(()=>send($("input").value.trim()))}
const Speech=window.SpeechRecognition||window.webkitSpeechRecognition
$("voice").hidden=!Speech
$("voice").onclick=()=>{const rec=new Speech();rec.lang="en-IN";rec.onresult=e=>{$("input").value=e.results[0][0].transcript.slice(0,1200);resize();say("")};rec.onerror=()=>say("Voice input unavailable. Please type instead.");rec.start();say("Listening…")}
ideas()
const startup=run(async()=>{
 const timer=setTimeout(()=>{$("mode").textContent="Loading campus search…"},1000)
 try{
   for(let attempt=0;;attempt++){
     try{stats=await api("status");break}
     catch(e){
       if(attempt>=2||![502,503,504].includes(e.status))throw e
       await new Promise(resolve=>setTimeout(resolve,5200))
     }
   }
 }finally{
   clearTimeout(timer)
   $("mode").textContent=!stats?"Connection unavailable":stats.provider==="local"?"Local search":stats.provider==="groq"?"Groq configured":stats.provider
 }
 try{user=(await api("auth/me")).user}catch(e){if(e.status!==401)throw e}
 await list()
})
