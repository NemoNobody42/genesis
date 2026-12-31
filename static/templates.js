let templates=[]
function templateOptions(selected){
 const group=(title,list)=>list.length?`<optgroup label="${title}">${list.map(t=>`<option value="${t.id}" ${t.id===selected?'selected':''}>${esc(t.name)}</option>`).join('')}</optgroup>`:''
 return '<option value="">Start from scratch</option>'+group('My templates',templates.filter(t=>!t.builtin))+group('Starter templates',templates.filter(t=>t.builtin))
}
function scheduleFields(c){
 const how=!c.interval?'':c.at?'day':'minutes'
 return `<label>Repeat<select name="repeat" data-repeat>${[['','Off, only when you ask'],['day','Every day at a set time'],['minutes','Every few minutes or hours']].map(([v,t])=>`<option value="${v}" ${how===v?'selected':''}>${t}</option>`).join('')}</select></label>
 <div data-when="day" ${how==='day'?'':'hidden'}><label>Time<input type="time" name="at" value="${esc(c.at||'08:00')}"></label></div>
 <div data-when="minutes" ${how==='minutes'?'':'hidden'}><label>Minutes between runs<input type="number" min="1" max="525600" name="interval" value="${c.interval||60}"></label></div>
 <div data-when="day minutes" ${how?'':'hidden'}><label>What to do each time<textarea rows="2" maxlength="4000" name="task" placeholder="Summarize changes since the last check.">${esc(c.task||'')}</textarea></label></div>`
}
const showRepeat=f=>{for(const x of f.querySelectorAll('[data-when]'))x.hidden=!f.elements.repeat.value||!x.dataset.when.split(' ').includes(f.elements.repeat.value)}
document.addEventListener('change',e=>{if('repeat' in e.target.dataset)showRepeat(e.target.form)})
const scheduleValues=f=>{
 const v=f.elements,how=v.repeat.value
 if(how==='day'&&!v.at.value)throw Error('Choose a time of day.')
 return {interval:how==='day'?1440:how?Number(v.interval.value):0,at:how==='day'?v.at.value:'',task:how?v.task.value.trim():''}
}
const repeats=c=>!c.interval?'On demand':c.at?`Every day at ${esc(c.at)}`:c.interval%60?`Every ${c.interval} minutes`:c.interval===60?'Every hour':`Every ${c.interval/60} hours`
function applyTemplate(f,t){
  f.elements.botname.value=t?.name||""
  f.elements.prompt.value=t?.prompt||""
  f.elements.repeat.value=!t?.interval?'':t.at?'day':'minutes'
  f.elements.interval.value=t?.interval||60
  f.elements.at.value=t?.at||'08:00'
  showRepeat(f)
  f.elements.task.value=t?.task||""
  const sel=f.querySelector('#engine')
  sel.value=engineList().includes(t?.engine)?t.engine:'genesis'
  sel.onchange()
}
function renderLibrary(){
 const free=bots.some(b=>b.name===null)
 const cards=list=>list.map(t=>`<article class="box template-card">
 <div class="row between"><span class="eyebrow">${engineTitle(t.engine)}</span><small>${repeats(t)}</small></div>
 <h2>${esc(t.name)}</h2><p>${esc(t.description||t.prompt.slice(0,160))}</p>
 <div class="row push">${free?btn('tpl-use:'+t.id,'Use template','','primary'):''}${btn('tpl-edit:'+t.id,t.builtin?'View':'Edit')}${btn('tpl-copy:'+t.id,'Duplicate','','plain')}</div></article>`).join('')
 const custom=templates.filter(t=>!t.builtin)
 $('section').innerHTML=`<div class="row between"><h1>Templates</h1>${btn('tpl-new','Create template','add','primary')}</div>
 <p>Save a role once and reuse it for independent agents. Changes here leave deployed agents untouched.</p>
 ${free?'':'<p>All agent slots are occupied. You can still create and edit templates.</p>'}
 <h2>My templates</h2><div class="grid template-grid">${custom.length?cards(custom):`<button class="box new-role" data-act="tpl-new">${icon('add')} Create your first template</button>`}</div>
 <h2>Starter templates</h2><div class="grid template-grid">${cards(templates.filter(t=>t.builtin))}</div>`
}
function templateEditor(t={},copy=false){
 const view=t.builtin&&!copy
 const id=copy?'':t.id||''
 const name=copy?(t.name||'').slice(0,41)+' copy':t.name||''
 modal.innerHTML=`<form id="template-form" class="wide-form" data-id="${id}"><div class="row between"><h2>${view?'Starter template':id?'Edit template':'Create template'}</h2>${btn('close','Cancel','','plain')}</div>
 <p>Only these fields are saved. Keep passwords and API keys out of instructions.</p>
 <fieldset class="form-columns" ${view?'disabled':''}><div>
 <label>Template name<input name="titleField" maxlength="48" value="${esc(name)}" required></label>
 <label>Description<textarea name="description" rows="2" maxlength="240" placeholder="When should this template be used?">${esc(t.description)}</textarea></label>
 <label>Instructions<textarea name="prompt" maxlength="12000" rows="5" required placeholder="Describe the role, what it should do, and its limits.">${esc(t.prompt)}</textarea></label>
 </div><div>
 <label>Preferred engine<select name="engine">${engineList().map(n=>`<option value="${n}" ${t.engine===n?'selected':''}>${engineTitle(n)}</option>`).join('')}</select></label>
 <h3>Recurring task</h3>
 ${scheduleFields(t)}</div></fieldset>
 <div class="row between form-end">${view?btn("tpl-copy:"+t.id,"Duplicate and edit","","primary"):(id?btn('tpl-delete:'+id,'Delete template','','plain'):'')+'<button class="primary">Save template</button>'}</div></form>`
 if(!modal.open)modal.showModal()
}
async function templateAction(action,id){
 const t=templates.find(v=>v.id===id)
 if(action==='tpl-use')return configure(false,t)
 if(action==='tpl-agent')return templateEditor({...configured.config,name:configured.config.name.slice(0,39)+' template'})
 if(action==='tpl-delete'){
    if(!confirm('Delete this template? Deployed agents will be unchanged.'))return
    templates=await api('templates',{action:'delete',id})
    modal.close()
    renderLibrary()
    return
 }
 templateEditor(t,action==='tpl-copy')
}
async function saveTemplate(f){
 const v=f.elements
 const template={name:v.titleField.value.trim(),description:v.description.value,prompt:v.prompt.value,engine:v.engine.value,...scheduleValues(f)}
 templates=await api('templates',{action:'save',id:f.dataset.id,template})
 modal.close()
 if(current==='templates')renderLibrary()
 notice("Template saved")
}
