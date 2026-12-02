const $ = s => document.querySelector(s);
let user = null, conversationId = null, busy = false;

async function api(path, options={}) {
  const res = await fetch(path, {credentials:'same-origin', ...options});
  if (!res.ok) {
    let data={}; try { data=await res.json(); } catch {}
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return res.json();
}

function el(tag, className, text) {
  const node=document.createElement(tag); if(className) node.className=className;
  if(text!==undefined) node.textContent=text; return node;
}

function showView(name) {
  document.querySelectorAll('.view').forEach(v=>v.classList.toggle('active',v.id===name+'-view'));
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('active',b.dataset.view===name));
  if(name==='documents') loadDocuments();
  if(name==='admin') { loadDocuments(); loadFeedback(); }
}

function showApp() {
  $('#login').hidden=true; $('#app').hidden=false;
  $('#user-name').textContent=user.display_name;
  $('#user-role').textContent=user.role==='head_office'?'Head office':user.role==='admin'?'Administrator':user.packages.join(', ');
  $('#user-initial').textContent=user.display_name.charAt(0);
  $('#admin-nav').hidden=user.role!=='admin';
  $('#as-on').value=new Date().toLocaleDateString('en-CA');
  loadConversations();
}

async function loadConversations() {
  const list=$('#conversations'); list.replaceChildren();
  try { for(const c of await api('/api/conversations')) {
    const b=el('button','conversation-item',c.title); b.onclick=()=>openConversation(c.id); list.append(b);
  }} catch {}
}

function resetChat() {
  conversationId=null;
  const messages=$('#messages'); messages.replaceChildren();
  const welcome=el('div','welcome');
  welcome.innerHTML='<div class="welcome-icon">✦</div><h3>What would you like to know?</h3><p>Ask about a clause, test frequency, circular, meeting decision, or scanned memo. Answers link to the exact source page.</p><div class="suggestions"><button>What does clause 505.3 say?</button><button>What is the DBM core density test frequency?</button><button>What does the scanned safety memo require for night paving?</button></div>';
  messages.append(welcome); wireSuggestions();
}

function wireSuggestions() {
  document.querySelectorAll('.suggestions button').forEach(b=>b.onclick=()=>{$('#question').value=b.textContent; $('#ask-form').requestSubmit();});
}

function renderCitedText(container, text, citations) {
  container.replaceChildren();
  const pattern=/\[[^\]]+, page \d+\]/g;
  let previous=0, match;
  while((match=pattern.exec(text))) {
    container.append(document.createTextNode(text.slice(previous,match.index)));
    const citation=citations.find(c=>`[${c.title}, page ${c.page}]`===match[0]);
    if(citation) {
      const a=el('a','citation-link',match[0]); a.href='/viewer?chunk='+citation.chunk_id;
      a.target='_blank'; a.rel='noopener'; container.append(a);
    } else container.append(document.createTextNode(match[0]));
    previous=pattern.lastIndex;
  }
  container.append(document.createTextNode(text.slice(previous)));
}

function addMessage(role, text='', citations=[], id=null, closest=[]) {
  $('.welcome')?.remove();
  const row=el('div','message '+role);
  if(role==='assistant') row.append(el('div','answer-mark','✦'));
  const content=el('div','message-content');
  const body=el('div','message-body');
  renderCitedText(body,text,citations); content.append(body);
  if(closest.length) {
    const near=el('div','closest'); near.append(el('strong','', 'Closest passages'));
    for(const c of closest){const a=el('a','',`${c.title} · page ${c.page}`);a.href='/viewer?chunk='+c.chunk_id;a.target='_blank';near.append(a);}
    content.append(near);
  }
  if(role==='assistant' && id) {
    const actions=el('div','answer-actions');
    for(const [rating,label] of [[1,'👍 Helpful'],[-1,'👎 Needs work']]) {
      const b=el('button','',label); b.onclick=async()=>{
        const comment=rating===-1 ? (prompt('What should be improved? (optional)') || '') : '';
        try {await api('/api/feedback',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_id:id,rating,comment})});actions.textContent='Feedback saved. Thank you.';} catch(e){actions.textContent=e.message;}
      }; actions.append(b);
    } content.append(actions);
  }
  row.append(content); $('#messages').append(row); $('#messages').scrollTop=$('#messages').scrollHeight;
  return body;
}

async function openConversation(id) {
  showView('chat'); conversationId=id;
  const data=await api('/api/conversations/'+id); $('#messages').replaceChildren();
  for(const m of data.messages) addMessage(m.role,m.text,m.citations,m.role==='assistant'?m.id:null);
}

async function ask(question) {
  if(busy) return; busy=true;
  $('#ask-form button').disabled=true;
  addMessage('user',question);
  const body=addMessage('assistant','Searching the project documents…');
  let text='', citations=[], closest=[], messageId=null;
  try {
    const response=await fetch('/api/chat',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({question,as_on:$('#as-on').value,conversation_id:conversationId})});
    if(!response.ok) {const err=await response.json();throw new Error(err.detail||'Chat failed');}
    const reader=response.body.getReader(), decoder=new TextDecoder();let buffer='';
    while(true) {
      const {value,done}=await reader.read();if(done)break;
      buffer+=decoder.decode(value,{stream:true});
      let split;
      while((split=buffer.indexOf('\n\n'))>=0) {
        const block=buffer.slice(0,split);buffer=buffer.slice(split+2);
        const name=block.match(/^event: (.+)$/m)?.[1];
        const raw=block.match(/^data: (.+)$/m)?.[1]; if(!raw)continue;
        const data=JSON.parse(raw);
        if(name==='start'){conversationId=data.conversation_id;messageId=data.message_id;body.textContent='';}
        if(name==='delta'){text+=data.text;body.textContent=text;$('#messages').scrollTop=$('#messages').scrollHeight;}
        if(name==='done'){citations=data.citations;closest=data.closest;}
      }
    }
    renderCitedText(body,text,citations);
    const row=body.closest('.message');
    if(closest.length){const near=el('div','closest');near.append(el('strong','', 'Closest passages'));for(const c of closest){const a=el('a','',`${c.title} · page ${c.page}`);a.href='/viewer?chunk='+c.chunk_id;a.target='_blank';near.append(a);}row.querySelector('.message-content').append(near);}
    if(messageId){const actions=el('div','answer-actions');for(const [rating,label] of [[1,'👍 Helpful'],[-1,'👎 Needs work']]){const b=el('button','',label);b.onclick=async()=>{const comment=rating===-1?(prompt('What should be improved? (optional)')||''):'';await api('/api/feedback',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message_id:messageId,rating,comment})});actions.textContent='Feedback saved. Thank you.'};actions.append(b);}row.querySelector('.message-content').append(actions);}
    loadConversations();
  } catch(e){body.textContent=e.message;}
  finally{busy=false;$('#ask-form button').disabled=false;}
}

async function loadDocuments() {
  try {
    const docs=await api('/api/documents');
    const list=$('#document-list');list.replaceChildren();
    const ready=docs.filter(d=>d.active && d.status==='ready');
    for(const d of ready){
      const card=el('div','document-card');card.append(el('div','doc-icon','PDF'));
      const text=el('div','doc-details');text.append(el('span','doc-type',d.doc_type.toUpperCase()),el('h4','',d.title),el('p','',`${d.package} · ${d.page_count} page${d.page_count===1?'':'s'} · Effective ${d.effective_date}`));
      card.append(text);const a=el('a','doc-open','Open ↗');a.href='/api/documents/'+d.id+'/file';a.target='_blank';card.append(a);list.append(card);
    }
    if(!ready.length)list.append(el('p','empty','No documents are ready yet. Indexing may still be running.'));
    if(user.role==='admin'){
      const admin=$('#admin-documents');admin.replaceChildren();
      for(const d of docs){const row=el('div','admin-doc');const status=el('span','status '+d.status,d.status);row.append(el('strong','',`#${d.id} ${d.title}`),status,el('small','',`${d.package} · ${d.doc_type}${d.replaces_id?' · replaces #'+d.replaces_id:''}`));if(d.error)row.append(el('p','error',d.error));admin.append(row);}
    }
  } catch(e){$('#document-list').textContent=e.message;}
}

async function loadFeedback(){
  const list=$('#feedback-list');list.replaceChildren();
  try {const items=await api('/api/feedback');if(!items.length)list.append(el('p','empty','No feedback yet.'));
    for(const f of items){const row=el('div','feedback-item');row.append(el('strong','',`${f.rating>0?'👍':'👎'} ${f.username}`),el('p','',f.comment||'No comment'),el('small','',f.answer_text.slice(0,160)));list.append(row);}
  }catch(e){list.textContent=e.message;}
}

$('#login-form').onsubmit=async e=>{e.preventDefault();$('#login-error').textContent='';const f=new FormData(e.currentTarget);try{await api('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(f))});user=await api('/api/me');showApp();}catch(err){$('#login-error').textContent=err.message;}};
$('#logout').onclick=async()=>{await api('/api/logout',{method:'POST'});location.reload();};
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>showView(b.dataset.view));
$('#new-chat').onclick=resetChat;
$('#ask-form').onsubmit=e=>{e.preventDefault();const q=$('#question').value.trim();if(q){$('#question').value='';ask(q);}};
$('#question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();$('#ask-form').requestSubmit();}};
$('#upload-form').onsubmit=async e=>{e.preventDefault();const form=e.currentTarget;const data=new FormData(form);for(const k of ['amends_document_id','amends_clause','replaces_id'])if(!data.get(k))data.delete(k);$('#upload-message').textContent='Uploading…';try{const result=await api('/api/documents',{method:'POST',body:data});$('#upload-message').textContent=`Document #${result.id} queued for indexing.`;form.reset();loadDocuments();}catch(err){$('#upload-message').textContent=err.message;}};
wireSuggestions();
api('/api/me').then(u=>{user=u;showApp();}).catch(()=>{});
setInterval(()=>{if(user?.role==='admin' && $('#admin-view').classList.contains('active'))loadDocuments();},3000);
