let teamState={}
function shell(id,active,free){
 const n=active.reduce((sum,b)=>sum+(b.pending||0),0)
 const link=(key,title,ico,on=id===key)=>btn(key,title,ico,on?"selected":"")
 const agent=b=>`<div class="agent-link"><button type="button" data-act="bot:${b.id}" class="${id===b.id?"selected":""}">${lamp(b)}<span><span class="with-origin">${esc(b.name)}${originMark(b,false)}</span><small data-status>${esc(quietText(b))}</small></span></button>${agentConfig(b)}</div>`
 const titles={templates:"Templates",approvals:"Approvals",settings:"Settings",endpoints:"Endpoints",comms:"Communications",connections:"Connections",guided:"Set up an agent",handbook:"Handbook",insights:"Insights",machines:"Machines",control:"Overseer access"}
 app.innerHTML=`<aside><button type="button" class="brand" data-act="home" title="Overview">${icon("genesis")}Resonance</button><button type="button" class="fold" data-fold>${icon("panelleft")}</button><button type="button" class="ask-side" data-side="open" hidden></button><button type="button" class="menu" data-menu aria-expanded="false">Menu</button>
 <div class="rail"><div class="rail-group">
 ${link("home","Overview","grid",id===null)}${link("approvals",`Approvals <b>${n||""}</b>`,"key")}${link("comms",`Communications <b>${mail.waiting.length||""}</b>`,"mail")}${link("insights","Insights","chart")}</div>
 <div class="rail-group"><small>Agents</small>${inOrder(active).map(agent).join("")}
 ${link("new","Deploy agent","add",id==="guided")}</div>
 <div class="rail-group"><small>Workspace</small>${link("templates","Templates","web")}${link("handbook","Handbook","book",id==="handbook")}${link("settings",`Settings <b>${release?.newer?1:""}</b>`,"genesis",["settings","endpoints","connections","machines","control"].includes(id))}</div>
 <div class="rail-foot">${btn("profile",`<span class="avatar" aria-hidden="true">${esc([...profile.name][0].toUpperCase())}</span><span>${esc(profile.name)}</span>`)}<button type="button" data-act="logout" title="Sign out" aria-label="Sign out">${icon("exit")}</button></div></div></aside>
 <main><header><span class="sr-only">${esc(bots[id]?.name||titles[id]||"Overview")}</span>${["endpoints","connections","machines","control"].includes(id)?btn("settings","Back to settings"):""}</header><section></section></main>`
 foldRail()
 showSide()
}
function workspaceSettings(){
 renderSettings()
 showSession()
 showLinks().catch(e=>notice(e.message))
 showStations()
 showSearchKey().catch(e=>notice(e.message))
 showSafety().catch(e=>notice(e.message))
 showVoice().catch(e=>notice(e.message))
 $(".settings").insertAdjacentHTML("beforeend",`<form class="box" id="team"><h2>Overseer</h2>
 <p>Choose one agent to see team status and delegate tasks from chat. Each recipient uses its own permissions. Results return to the overseer.</p>
 <label>Coordinator<select name="lead"><option value="">None</option>${bots.filter(b=>b.name&&(b.engine==="genesis"||atAddress(b))).map(b=>`<option value="${b.id}" ${b.id===teamState.overseer?"selected":""}>${esc(b.name)}${twin(b.id) ? ", slot " + b.id : ""}</option>`).join("")}</select></label><div class="row"><button class="primary">Save overseer</button>${btn("control","Manage access","key")}</div><small>Manage access sets which agents’ OpenClaw and Hermes settings it may change.${bots.some(atAddress) ? " An agent at an address also needs a key from its Tools page to lead. Connect it again after you choose it, so it sees its new tools." : ""}</small></form>
 <section class="box" id="set-replies"></section><section class="box" id="backups"></section><section class="box" id="updates"></section>`)
 showPush().catch(e=>notice(e.message))
 showReplyRules().catch(e=>notice(e.message))
 showBackups().catch(e=>notice(e.message))
 paintUpdates()
 followUpdate()
}
async function saveTeam(f){
 await api("team",{overseer:f.elements.lead.value||null})
 await load("settings");notice("Overseer saved")
}
// The overseer's label next to its name opens who it leads and how they are doing.
function teamMenu(b){
 const label=esc(titles(b)),peers=bots.some(x=>x.name&&x.id!==b.id)
 if(!label)return ""
 return b.id===teamState.overseer&&peers?`<details class="switch team"><summary class="title" aria-label="${label}, show its team">${label}</summary><div></div></details>`:`<small class="title">${label}</small>`
}
function teamRows(){
 return bots.filter(b=>b.name&&b.id!==teamState.overseer).map(b=>btn("bot:"+b.id,`${lamp(b)}<span>${esc(b.name)}</span>${status(b)}`)).join("")
}
addEventListener("toggle",async e=>{
 const menu=e.target
 if(!menu.matches?.(".switch.team")||!menu.open)return
 const list=menu.querySelector("div")
 list.innerHTML=teamRows()
 try{bots=await api("bots");if(list.isConnected)list.innerHTML=teamRows()}catch{}
},true)
addEventListener("click",e=>{
 const menu=document.querySelector(".switch.team[open]")
 if(menu&&!menu.contains(e.target))menu.open=false
})
addEventListener("keydown",e=>{
 const menu=e.key==="Escape"&&document.querySelector(".switch.team[open]")
 if(menu){menu.open=false;menu.querySelector("summary").focus()}
})
function removalCards(slot){
 return (bots.find(b=>b.id===slot)?.removals||[]).map(r=>`<article class="box review"><h3>Delete ${esc(r.name)}?</h3>
 <p>${esc(bots.find(b=>b.id===slot).name)} asks to delete this agent for good.${twin(r.slot)?` Another agent has the same name. This is the one in slot ${r.slot}, on ${engineTitle(bots.find(b=>b.id===r.slot).engine)}.`:""} Its reason:</p><pre>${esc(r.reason)}</pre><p>Nothing is deleted until you approve this and then type its name.</p>
 <div class="row">${btn("room-drop:"+r.slot+","+r.id,"Approve deletion","","danger")}${btn("room-spare:"+slot+","+r.id,"Deny")}</div></article>`).join("")
}
function cards(slot,s){
 return permitCards(slot)+changeCards(slot)+removalCards(slot)+[s.draft,...s.requests].filter(Boolean).map(r=>{
 const draft=r===s.draft
 return `<article class="box review"><h3>${draft?"Review standing instructions":isChannel(r)?"Send this message?":(r.name?esc(r.name)+": ":"")+esc(r.tool)}</h3>
 ${draft?`<pre>${esc(r.instructions)}</pre><p>Approval enables autonomous protocols within the configured permissions.</p>`:isChannel(r)?`<p>${esc(kinds[r.kind][0])}${r.args.to?" to "+esc(r.args.to):""}${r.name&&r.name!==kinds[r.kind][0]?", "+esc(r.name):""}. Expires ${date(r.expires)}</p>${r.args.subject?`<p><strong>${esc(r.args.subject)}</strong></p>`:""}<pre>${esc(r.args.text)}</pre>`:r.kind==="browser"?browserStep(r):`<p>${esc(r.method)} ${esc(r.url)} · Expires ${date(r.expires)}</p><pre>${esc(JSON.stringify(r.args,null,2))}</pre>`}
 ${r.why?`<p class="why">Look closely. ${esc(r.why[0].toUpperCase()+r.why.slice(1))}.</p>`:""}
 <div class="row">${r.ok?`<strong class="queued" role="status"><span class="lamp busy" aria-hidden="true"></span>Approved. ${draft?"Applies":"Runs"} when the current task ends</strong>`:btn("room-yes:"+slot+","+r.id,draft?"Approve instructions":r.args?.hour?"Allow for an hour":"Allow once","","primary")}${btn("room-no:"+slot+","+r.id,r.ok?"Cancel":draft?"Discard":"Deny")}${draft&&current===slot?btn("room-edit","Revise"):""}</div></article>`
 }).join("")
}
async function approvals(active){
 const list=await Promise.all(active.filter(b=>b.pending||b.queued||b.changes?.length).map(async b=>`<section class="from">${btn("bot:"+b.id,esc(b.name))}<div class="fit cards">${cards(b.id,await api(b.id+"/pending",{}))}</div></section>`))
 if(current==="approvals")$("section").innerHTML=`<div class="row between"><h1>Approvals</h1>${btn("approvals","Refresh")}</div><div class="fit cards">${mailCards()}</div>${list.join("")||(mail.waiting.length?"":"<p>No requests waiting for review.</p>")}`
}
function roomReview(){
 $("#review").innerHTML=setupCards(current)+cards(current,state)+(!state.approved&&!state.draft?`<div class="box review"><p>Chat about what I should do, then review my standing instructions to enable protocols.</p><div class="row">${btn("room-draft","Draft from chat")}${btn("room-edit","Write instructions")}</div></div>`:"")
}
function protocolPanel(){
 const c=state.config
 return `<div class="box review"><h2>Standing instructions</h2><pre>${esc(c.prompt)}</pre><div class="row">${btn("room-edit","Edit instructions")}${state.approved?btn("room-plan","Create protocol","","primary"):"Review instructions in Chat first."}</div></div>${goalPanel()}
 <div class="fit cards">${c.interval&&c.task?`<div class="box review">${repeats(c)}${c.at?` (${esc(c.timezone||"UTC")})`:""}: ${esc(c.task)}</div>`:""}
 ${state.jobs.map(j=>`<article class="box review"><h2>${esc(j.name)}</h2><p>${j.cron?esc(j.cron+" · "+j.timezone):j.interval?"Every "+j.interval+" minutes":"On demand"} · ${j.enabled?"Enabled":"Paused"}</p>
 <ol>${j.steps.map(s=>`<li>${esc(s)}</li>`).join("")}</ol><p>${j.next?"Next run "+date(j.next):""} ${j.last?"Last run "+date(j.last):""}</p><div class="row">${(state.runs||[]).includes(j.id)?"<strong>Runs when the current task ends</strong>":j.enabled?btn("room-run:"+j.id,"Run now"):""}${btn("room-toggle:"+j.id,j.enabled?"Pause":"Enable")}${btn("room-delete:"+j.id,"Delete")}</div></article>`).join("")||"<p>No protocols yet. Describe a routine and when to run it in chat.</p>"}</div>`
}
async function roomAction(act,arg){
 if(act==="room-edit"){
 modal.innerHTML=`<form id="instructions"><h2>Draft instructions</h2><textarea required maxlength="12000" rows="6" aria-label="Instructions">${esc(state.draft?.instructions||state.config.prompt)}</textarea><div class="row">${btn("close","Cancel")}<button class="primary">Review draft</button></div></form>`
 return modal.showModal()
 }
 if(act==="room-plan"){
 tab="Chat";await panel();$("#chat").elements.mode.value="manage";$("#chat textarea").focus();return
 }
 if(act==="room-draft"){
 await request("chat",{text:"Draft my standing instructions from our conversation.",mode:"draft"})
 }else if(act==="room-drop"){
 const [slot,id]=arg.split(",")
 await api("team/removal",{id,approve:true})
 configured={...await api(slot+"/state",{}),id:slot,request:id}
 return deleteForm()
 }else if(act==="room-change"||act==="room-keep"){
 await api("control",{action:"decide",id:arg,approve:act==="room-change"})
 if(act==="room-change")notice("Approved. It applies when that agent is free")
 }else if(act==="room-spare"){
 await api("team/removal",{id:arg.split(",")[1],approve:false})
 }else if(["room-yes","room-no"].includes(act)){
 const [slot,id]=arg.split(",")
 const done=await api(slot+"/decision",{id,approve:act==="room-yes"})
 if(done.queued)notice("Approved. It goes ahead when the current task ends")
 }else{
 if(act==="room-delete"&&!confirm("Delete this protocol?"))return
 await request("protocol",{id:arg,command:act.slice(5)})
 }
 if(current===null)return await refreshHome()
 await load(current)
}
async function saveInstructions(f){
 await request("draft",{instructions:f.querySelector("textarea").value})
 modal.close();tab="Chat";await load(current)
}
