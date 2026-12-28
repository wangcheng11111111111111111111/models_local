<script setup>
import { ref, computed, nextTick, onMounted } from 'vue'
import MarkdownIt from 'markdown-it'
import Welcome from './Welcome.vue'
import {
  PhSidebarSimple, PhPlus, PhMagnifyingGlass, PhChatCircle, PhGearSix, PhMoon,
  PhSun, PhArrowUp, PhStop, PhSlidersHorizontal, PhTrash, PhX, PhCopy, PhCheck,
  PhCaretDown, PhCpu, PhLockSimple,
  PhClockCounterClockwise, PhArrowClockwise
} from '@phosphor-icons/vue'

const md = new MarkdownIt({breaks:true})
md.disable('image')
const notice = ref('')
let timer
function notify(text){
  notice.value=text
  clearTimeout(timer)
  timer=setTimeout(()=>notice.value='',3200)
}
function read(key, fallback){
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback }
  catch { return fallback }
}
const chats = ref([])
const ready = ref(false)
const loadError = ref(false)
async function sessions(action, data){
  const options=action ? {
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({action,data})
  } : {}
  const response=await fetch('/api/sessions',options)
  if(!response.ok) throw Error('无法读写会话文件')
  return (await response.json()).chats
}
async function loadChats(){
  loadError.value=false
  try {
    const old=read('local-chats',null)
    chats.value=old ? await sessions('import',old) : await sessions()
    ready.value=true
    if(old){
      try { localStorage.removeItem('local-chats') }
      catch { notify('迁移成功，浏览器中的旧副本仍保留。') }
    }
  } catch { loadError.value=true }
}
const prefs = ref(read('local-prefs',{temperature:0.7,limit:2048,dark:false}))
function save(){
  try {
    localStorage.setItem('local-prefs',JSON.stringify(prefs.value))
  } catch { notify('浏览器无法保存设置，请检查可用空间。') }
}
const mobile=matchMedia('(max-width: 760px)')
function savedSidebar(){
  try { return localStorage.getItem('local-sidebar-open')==='1' }
  catch { return false }
}
function saveSidebar(value){
  if(mobile.matches) return
  try { localStorage.setItem('local-sidebar-open',value?'1':'0') }
  catch {}
}
const sidebar=ref(false)
if(!mobile.matches) sidebar.value=savedSidebar()
function setSidebar(value){
  sidebar.value=value
  saveSidebar(value)
}
mobile.onchange=()=>sidebar.value=mobile.matches?false:savedSidebar()
const model=ref(null), info=ref(false), settings=ref(), search=ref(false), query=ref('')
const id=ref(null), draft=ref(''), input=ref(), feed=ref(), copied=ref(null)
const current=computed(()=>chats.value.find(c=>c.id===id.value))
const filtered=computed(()=>chats.value.filter(c=>c.messages.some(m=>m.content.toLowerCase().includes(query.value.trim().toLowerCase()))))
const active=ref(null)
const phase=ref('')
const systemPrompt=ref('')
const promptDirty=ref(false)
const promptSaving=ref(false)
const promptStatus=ref('')
const promptRevision=ref('')
const promptConflict=ref(false)
const PROMPT_DRAFT_KEY='local-system-prompt-draft'
const promptBytes=computed(()=>new TextEncoder().encode(systemPrompt.value).length)
const promptTooLarge=computed(()=>promptBytes.value>262144)
const promptHint=computed(()=>promptStatus.value || `${promptBytes.value.toLocaleString()} / 262,144 字节`)
let controller
async function status(){
  try {
    const response=await fetch('/api/model')
    model.value=await response.json()
  } catch { model.value=null }
}
async function loadPrompt(){
  return loadPromptForce(false)
}
async function loadPromptForce(force){
  if(promptDirty.value && !force){
    promptStatus.value='存在未保存修改'
    return
  }
  const previousDirty=promptDirty.value
  const previousConflict=promptConflict.value
  if(force){
    promptDirty.value=false
    promptConflict.value=false
  }
  if(!force){
    try {
      const raw=localStorage.getItem(PROMPT_DRAFT_KEY)
      if(raw!==null){
        let draft
        try { draft=JSON.parse(raw) }
        catch { draft={content:raw,revision:''} }
        systemPrompt.value=draft.content ?? ''
        promptRevision.value=draft.revision || ''
        promptDirty.value=true
        promptStatus.value='已恢复未保存草稿'
        return
      }
    } catch {}
  }
  promptStatus.value=''
  try {
    const response=await fetch('/api/system-prompt')
    if(!response.ok) throw Error()
    const data=await response.json()
    systemPrompt.value=data.content
    promptRevision.value=data.revision || ''
    promptDirty.value=false
    promptConflict.value=false
    try { localStorage.removeItem(PROMPT_DRAFT_KEY) }
    catch {}
  } catch {
    if(force){
      promptDirty.value=previousDirty
      promptConflict.value=previousConflict
    }
    promptStatus.value='读取失败'
  }
}
function storePromptDraft(){
  try {
    localStorage.setItem(PROMPT_DRAFT_KEY,JSON.stringify({
      content:systemPrompt.value,revision:promptRevision.value
    }))
  } catch {}
}
function markPromptDirty(){
  promptDirty.value=true
  promptStatus.value=promptTooLarge.value?'超过 256 KB 限制':'未保存'
  storePromptDraft()
}
async function savePrompt(){
  if(promptSaving.value) return false
  if(!promptDirty.value) return true
  if(promptTooLarge.value){
    promptStatus.value='超过 256 KB 限制，无法保存'
    return false
  }
  const sent=systemPrompt.value
  const sentRevision=promptRevision.value
  promptSaving.value=true
  promptStatus.value='正在保存…'
  try {
    const response=await fetch('/api/system-prompt',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({content:sent,revision:sentRevision || undefined})
    })
    const data=await response.json().catch(()=>({}))
    if(response.status===409 && data.code==='prompt_conflict'){
      promptConflict.value=true
      promptDirty.value=true
      promptStatus.value=data.error || '文件已被修改，请重新加载。'
      return false
    }
    if(!response.ok) throw Error(data.error || '保存失败，请检查后端服务。')
    promptRevision.value=data.revision || sentRevision
    promptConflict.value=false
    if(systemPrompt.value===sent){
      systemPrompt.value=data.content
      promptDirty.value=false
      promptStatus.value='已保存'
      try { localStorage.removeItem(PROMPT_DRAFT_KEY) }
      catch {}
      notify('系统提示词已保存，下一条消息生效。')
    }else{
      promptDirty.value=true
      promptStatus.value='先前内容已保存，当前修改尚未保存'
      storePromptDraft()
      notify('已保存先前内容，当前修改尚未保存。')
    }
    return true
  } catch(e){
    promptStatus.value=e.message || '保存失败，请检查后端服务。'
    return false
  } finally {
    promptSaving.value=false
  }
}
async function finishSettings(){
  if(promptSaving.value) return
  if(await savePrompt()) settings.value.close()
}
function closeSettings(){
  settings.value.close()
}
function onSettingsClose(){
  save()
}
async function openSettings(){
  settings.value.showModal()
  await loadPrompt()
}
onMounted(()=>{loadChats(); status(); loadPrompt(); setInterval(status,30000)})
function scroll(){
  if(feed.value) feed.value.scrollTop=feed.value.scrollHeight
}
async function selectChat(value=null){
  id.value=value
  draft.value=''
  query.value=''
  search.value=false
  if(mobile.matches) setSidebar(false)
  await nextTick()
  scroll()
  resize()
  if(!mobile.matches) input.value.focus()
}
async function remove(chat){
  if(active.value===chat.id) return notify('请先停止生成')
  if(!confirm('确定删除这段对话吗？')) return
  try { await sessions('delete',{id:chat.id}) }
  catch { return notify('删除失败，请检查后端服务。') }
  chats.value=chats.value.filter(c=>c.id!==chat.id)
  if(id.value===chat.id) selectChat()
}
function resize(){
  input.value.style.height='auto'
  input.value.style.height=input.value.scrollHeight+'px'
}
async function copy(m){
  try {
    await navigator.clipboard.writeText(m.content)
    copied.value=m
    setTimeout(()=>copied.value=null,1500)
  } catch { notify('复制失败，请手动选择文字') }
}
function key(e){
  if(e.key==='Enter' && !e.shiftKey && !e.isComposing && e.keyCode!==229){
    e.preventDefault()
    send()
  }
}
async function send(retry=false){
  const text=draft.value.trim()
  if(!ready.value || active.value || (!retry&&!text)) return
  if(!current.value){
    id.value=crypto.randomUUID()
    chats.value.unshift({id:id.value,messages:[]})
  }
  const chat=current.value
  chats.value=[chat,...chats.value.filter(c=>c.id!==chat.id)]
  const list=chat.messages
  if(retry) list.pop()
  else {
    list.push({role:'user',content:text})
    draft.value=''
  }
  const messages=list.filter(m=>m.content).map(({role,content})=>({role,content}))
  list.push({role:'assistant',content:''})
  const answer=list.at(-1)
  active.value=chat.id
  phase.value='正在准备上下文…'
  controller=new AbortController()
  await nextTick()
  resize()
  scroll()
  try {
    await sessions('save',{id:chat.id,memory:chat.memory,messages:[...list.slice(0,-1),
      {...answer,error:'生成中断，可重新生成。'}]})
    const res=await fetch('/api/chat',{
      method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
      body:JSON.stringify({id:chat.id,messages,memory:chat.memory,temperature:prefs.value.temperature,limit:prefs.value.limit})
    })
    if(!res.ok) throw Error(({409:'模型正在生成，请稍后重试。',413:'消息过长，请缩短后重试。'})[res.status] || '请求失败，请检查本地服务。')
    const reader=res.body.pipeThrough(new TextDecoderStream()).getReader()
    let buffer='',finished=false
    while(!finished){
      const {done,value}=await reader.read()
      if(done) throw Error('连接中断，请重新生成。')
      const stick=feed.value && feed.value.scrollHeight-feed.value.scrollTop-feed.value.clientHeight<100
      const lines=(buffer+value).split('\n')
      buffer=lines.pop()
      for(const line of lines){
        const event=JSON.parse(line)
        if(event.error) throw Error(event.error)
        if(event.status) phase.value=event.status
        if(event.memory){
          chat.memory=event.memory
          answer.context={used:event.used,compressed:event.memory.count||0,limit:event.limit}
        }
        if(event.done) finished=true
        if(event.text) answer.content+=event.text
      }
      if(stick && id.value===chat.id) nextTick(scroll)
    }
    if(!answer.content) answer.error='模型没有返回内容，请重试。'
  } catch(e){
    answer.error=controller.signal.aborted?'已停止生成':e instanceof TypeError?'无法连接本地模型，请检查服务。':e.message
  } finally {
    try { await sessions('save',chat) }
    catch { notify('对话未保存，请检查后端服务和文件权限。') }
    active.value=null
    if(!model.value) status()
  }
}
</script>

<template>
<div class="shell" :class="{dark:prefs.dark}" @click="info=false" @keydown.esc="info=false">
  <div v-if="sidebar && mobile.matches" class="shade" @click="setSidebar(false)"></div>
  <aside v-if="sidebar || !mobile.matches" :class="{collapsed:!sidebar && !mobile.matches}">
    <div class="brand">
      <button v-if="!sidebar && !mobile.matches" class="rail-logo" title="展开侧栏" @click="setSidebar(true)">
        <svg width="30" height="30" viewBox="-18 -18 36 36" aria-hidden="true">
          <rect v-for="n in 12" :key="n" :transform="'rotate('+n*30+')'" x="-2" y="-17" width="4.3" height="13" rx="2" fill="var(--accent)"/>
        </svg>
      </button>
      <template v-else>
        <svg width="30" height="30" viewBox="-18 -18 36 36" aria-hidden="true">
          <rect v-for="n in 12" :key="n" :transform="'rotate('+n*30+')'" x="-2" y="-17" width="4.3" height="13" rx="2" fill="var(--accent)"/>
        </svg>
        <span class="brand-name">Local Chat</span>
        <button title="收起侧栏" @click="setSidebar(false)"><PhSidebarSimple/></button>
      </template>
    </div>
    <button class="new" title="新建对话" @click="selectChat()"><PhPlus weight="bold"/><span class="side-label">新建对话</span></button>
    <button v-if="!sidebar && !mobile.matches" class="rail-action" title="查看历史对话" @click="setSidebar(true)">
      <PhClockCounterClockwise/>
    </button>
    <div class="history">
      <span>历史对话</span>
      <button :title="search?'关闭搜索':'搜索对话'" @click="search=!search;query=''"><PhX v-if="search"/><PhMagnifyingGlass v-else/></button>
    </div>
    <input v-if="search" v-model="query" class="search" placeholder="搜索对话内容" autofocus>
    <nav>
      <div v-for="c in filtered" :key="c.id" class="row" :class="{selected:c.id===id}">
        <button @click="selectChat(c.id)"><PhChatCircle/><span>{{c.messages[0].content}}</span></button>
        <button title="删除对话" @click="remove(c)"><PhTrash/></button>
      </div>
      <div v-if="!filtered.length" class="empty"><PhClockCounterClockwise/>{{query?'未找到相关对话':'暂无历史对话'}}</div>
    </nav>
    <button class="settings" title="设置" @click="openSettings"><PhGearSix/><span class="side-label">设置</span></button>
  </aside>
  <main>
    <header>
      <button v-if="!sidebar" title="展开侧栏" @click="setSidebar(true)"><PhSidebarSimple/></button>
      <button class="model" @click.stop="info=!info;status()">{{model?.name.split('-Q4')[0] || '本地模型'}} <PhCaretDown/></button>
      <span class="status" :class="{online:model}">{{model?'本地运行':'未连接'}}</span>
      <button class="theme" title="切换明暗主题" @click="prefs.dark=!prefs.dark;save()"><PhSun v-if="prefs.dark"/><PhMoon v-else/></button>
      <section v-if="info" class="info" @click.stop>
        <strong><PhCpu/>{{model?.name || '服务未连接'}}</strong>
        <p v-if="model">上下文 {{model.context.toLocaleString()}} tokens · 结构化记忆</p>
        <p v-else>请启动 backend/server.py</p>
        <small v-if="model?.session"><PhLockSimple/>对话保存在本机 {{model.session}}</small>
      </section>
    </header>
    <div class="workspace" :class="{start:!current}">
      <div v-if="!current" class="intro">
        <Welcome/>
        <h1>你好，有什么可以帮你？</h1>
      </div>
      <div v-else class="feed" ref="feed">
        <article v-for="(m,i) in current.messages" :key="i" :class="m.role">
          <div v-if="m.role==='user'" class="bubble">{{m.content}}</div>
          <template v-else>
            <strong><span class="spark">✳</span> {{model?.name.split('-Q4')[0] || '助手'}}</strong>
            <div v-if="m.content" class="prose" v-html="md.render(m.content)"></div>
            <small v-else-if="!m.error">{{phase || '正在生成…'}}</small>
            <p class="error" v-if="m.error">{{m.error}}</p>
            <div class="actions">
              <button v-if="m.content" title="复制回复" @click="copy(m)"><PhCheck v-if="copied===m"/><PhCopy v-else/></button>
              <button v-if="!active && i===current.messages.length-1" title="重新生成" @click="send(true)"><PhArrowClockwise/></button>
              <small v-if="m.context" :title="'本轮最多输出 '+m.context.limit+' tokens'">
                输入 {{m.context.used.toLocaleString()}} tokens
                <span v-if="m.context.compressed"> · 已归档 {{m.context.compressed}} 条历史消息</span>
              </small>
            </div>
          </template>
        </article>
      </div>
      <div class="composer">
        <button v-if="loadError" class="error" @click="loadChats">无法读取会话，请检查后端后点击重试</button>
        <textarea ref="input" rows="2" v-model="draft" @keydown="key" @input="resize" placeholder="输入消息，开始对话…" aria-label="输入消息"></textarea>
        <div class="tools">
          <button @click="openSettings"><PhSlidersHorizontal/>设置</button>
          <button class="send" v-if="active" title="停止生成" @click="controller.abort()"><PhStop weight="fill"/></button>
          <button class="send" v-else title="发送" :disabled="!ready || !draft.trim()" @click="send()"><PhArrowUp weight="bold"/></button>
        </div>
      </div>
    </div>
    <footer>内容由 AI 生成，请仔细甄别</footer>
  </main>
  <dialog ref="settings" class="settings-dialog" @close="onSettingsClose">
    <strong>设置<button title="关闭" @click="closeSettings"><PhX/></button></strong>
    <label class="prompt-field">系统提示词
      <small>{{promptHint}}</small>
      <textarea v-model="systemPrompt" spellcheck="false"
        @input="markPromptDirty"
        placeholder="留空则不发送系统提示词"></textarea>
    </label>
    <label>温度 <output>{{prefs.temperature}}</output><input type="range" min="0" max="2" step="0.1" v-model.number="prefs.temperature"></label>
    <label>最大输出长度 <output>{{prefs.limit}} tokens</output><input type="range" min="128" max="4096" step="128" v-model.number="prefs.limit"></label>
    <div class="tools dialog-tools">
      <button v-if="promptConflict" @click="loadPromptForce(true)">重新加载</button>
      <button @click="savePrompt" :disabled="!promptDirty || promptSaving || promptTooLarge">
        {{promptSaving ? '正在保存…' : '保存提示词'}}
      </button>
      <button @click="prefs.temperature=0.7;prefs.limit=2048">恢复默认</button>
      <button class="new" @click="finishSettings" :disabled="promptSaving">完成</button>
    </div>
  </dialog>
  <div v-if="notice" role="alert">{{notice}}</div>
</div>
</template>
