<script setup>
import { ref, computed, nextTick, onMounted } from 'vue'
import Knowledge from './Knowledge.vue'
const knowledgeId=ref('')
const library=ref()
const panel=ref('对话')
import MarkdownIt from 'markdown-it'
import Welcome from './Welcome.vue'
import {
  PhSidebarSimple, PhPlus, PhMagnifyingGlass, PhChatCircle, PhGearSix, PhMoon,
  PhSun, PhArrowUp, PhStop, PhSlidersHorizontal, PhTrash, PhX, PhCopy, PhCheck,
  PhCaretDown, PhCpu, PhLockSimple, PhBooks,
  PhClockCounterClockwise, PhArrowClockwise, PhUploadSimple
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
  const payload=await response.json().catch(()=>({}))
  if(!response.ok){
    const error=Error(payload.error || '无法读写会话文件')
    error.status=response.status
    error.code=payload.code
    throw error
  }
  return action==='save'?payload:payload.chats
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
const deletingChatIds=ref(new Set())
const deletedChatIds=new Set()
const currentDeleting=computed(()=>Boolean(id.value)&&
  (deletingChatIds.value.has(id.value)||deletedChatIds.has(id.value)))
const PROMPT_DRAFT_KEY='local-system-prompt-draft'
const promptBytes=computed(()=>new TextEncoder().encode(systemPrompt.value).length)
const promptTooLarge=computed(()=>promptBytes.value>262144)
const promptHint=computed(()=>promptStatus.value || `${promptBytes.value.toLocaleString()} / 262,144 字节`)
const serverConfig=ref({
  host:'',port:19357,frontend_port:5173,
  context_size:32768,summary_tokens:768,memory_tokens:4096,model:''
})
const configRevision=ref('')
const configActiveContext=ref(32768)
const configActiveNetwork=ref({host:'',port:0,frontend_port:0})
const configDirty=ref(false)
const configSaving=ref(false)
const configStatus=ref('')
const configConflict=ref(false)
const configRestart=ref(false)
const availableModels=ref([])
const activeModel=ref('')
const modelAvailable=ref(true)
const selectedModel=ref('')
const modelExtensions=ref(['.gguf'])
const modelSwitching=ref(false)
const modelStatus=ref('')
const modelUploading=ref(false)
const uploadProgress=ref(0)
const uploadName=ref('')
let uploadRequest
let uploadQueue=[]
let uploadPosition=0
let uploadId=''
let uploadCancelConfirmed=false
const modelOptions=computed(()=>{
  const models=[...availableModels.value]
  if(activeModel.value && !models.some(model=>model.name===activeModel.value)){
    models.unshift({name:activeModel.value,size:0,active:true})
  }
  return models
})
const uploadAccept=computed(()=>modelExtensions.value.join(','))
const uploadDisabled=computed(()=>modelUploading.value||modelSwitching.value||configSaving.value||configDirty.value)
const uploadCancellable=computed(()=>modelUploading.value&&uploadProgress.value<100)
const selectedModelComplete=computed(()=>modelOptions.value.find(model=>model.name===selectedModel.value)?.complete!==false)
let controller
let activeRun=null
let finishActiveRun=null
async function status(){
  try {
    const response=await fetch('/api/model')
    if(!response.ok) throw Error()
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
      promptStatus.value=data.error || '提示词已被修改，请重新加载。'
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
function applySettings(data){
  serverConfig.value=data.config
  configRevision.value=data.revision || ''
  configActiveContext.value=data.active_context
  configActiveNetwork.value=data.active_network || {host:'',port:0,frontend_port:0}
  configRestart.value=Boolean(data.restart_required)
  availableModels.value=data.models || []
  modelExtensions.value=data.model_extensions?.length?data.model_extensions:['.gguf']
  activeModel.value=data.active_model || ''
  modelAvailable.value=data.model_available !== false
  selectedModel.value=activeModel.value
  configDirty.value=false
  configConflict.value=false
}
async function loadSettings(force=false){
  if(configDirty.value && !force){
    configStatus.value='存在未保存修改'
    return
  }
  configStatus.value=''
  try {
    const response=await fetch('/api/settings')
    const data=await response.json()
    if(!response.ok) throw Error(data.error || '读取失败')
    applySettings(data)
  } catch {
    configStatus.value='读取失败'
  }
}
function markConfigDirty(){
  configDirty.value=true
  configStatus.value='未保存'
}
async function saveConfig(){
  if(configSaving.value) return false
  if(!configDirty.value) return true
  const sent={...serverConfig.value}
  configSaving.value=true
  configStatus.value='正在保存…'
  try {
    const response=await fetch('/api/settings',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({...sent,revision:configRevision.value || undefined})
    })
    const data=await response.json().catch(()=>({}))
    if(response.status===409 && data.code==='config_conflict'){
      configConflict.value=true
      configDirty.value=true
      configStatus.value=data.error || 'config.json 已被修改，请重新加载。'
      return false
    }
    if(!response.ok) throw Error(data.error || '保存失败')
    applySettings(data)
    configStatus.value=configRestart.value?'已保存，重启程序后生效':'已保存，下一条消息生效'
    notify(configRestart.value?'配置已保存，部分设置将在重启后生效。':'服务配置已保存。')
    return true
  } catch(e){
    configStatus.value=e.message || '保存失败，请检查后端服务。'
    return false
  } finally {
    configSaving.value=false
  }
}
function formatModelSize(bytes){
  return bytes>=1073741824?(bytes/1073741824).toFixed(2)+' GB':(bytes/1048576).toFixed(0)+' MB'
}
function splitModelInfo(name){
  const match=/^(.+)-(\d{5})-of-(\d{5})\.gguf$/i.exec(name)
  if(!match) return null
  return {prefix:match[1],index:Number(match[2]),count:Number(match[3])}
}
function makeLocalId(prefix){
  if(globalThis.crypto?.randomUUID) return crypto.randomUUID()
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,14)}`
}
function makeUploadId(){
  return makeLocalId('upload')
}
let lastUploadedName=''
function resetUploadQueue(){
  modelUploading.value=false
  uploadRequest=null
  uploadId=''
  uploadQueue=[]
  uploadPosition=0
}
function uploadModel(event){
  const selected=[...event.target.files||[]]
  event.target.value=''
  if(!selected.length||uploadDisabled.value||modelSwitching.value) return
  const known=new Set(availableModels.value.flatMap(model=>
    model.uploaded_parts||[model.name]).map(name=>name.toLowerCase()))
  const files=selected.filter(file=>!known.has(file.name.toLowerCase()))
  if(!files.length){
    modelStatus.value='所选模型文件均已存在'
    return
  }
  for(const file of files){
    const supported=modelExtensions.value.some(extension=>file.name.toLowerCase().endsWith(extension))
    if(!supported){
      modelStatus.value=`不支持的模型格式：${file.name}`
      return
    }
    if(file.size<8){
      modelStatus.value=`模型文件不完整：${file.name}`
      return
    }
  }
  const unique=new Set()
  for(const file of files){
    const name=file.name.toLowerCase()
    if(unique.has(name)){
      modelStatus.value=`选择了重复文件：${file.name}`
      return
    }
    unique.add(name)
  }
  files.sort((left,right)=>{
    const a=splitModelInfo(left.name),b=splitModelInfo(right.name)
    if(a&&b&&a.prefix.toLowerCase()===b.prefix.toLowerCase()&&a.count===b.count) return a.index-b.index
    return 0
  })
  uploadQueue=files
  uploadPosition=0
  modelUploading.value=true
  beginNextUpload()
}
function beginNextUpload(){
  const file=uploadQueue[uploadPosition]
  if(!file){
    finishUploadQueue()
    return
  }
  uploadProgress.value=0
  uploadName.value=file.name
  uploadCancelConfirmed=false
  uploadId=makeUploadId()
  modelStatus.value=`正在上传 ${file.name}（${uploadPosition+1}/${uploadQueue.length}）…`
  const request=new XMLHttpRequest()
  uploadRequest=request
  request.open('POST',`/api/models/upload?filename=${encodeURIComponent(file.name)}`)
  request.setRequestHeader('Content-Type','application/octet-stream')
  request.setRequestHeader('X-Upload-Id',uploadId)
  request.responseType='json'
  request.upload.onprogress=progress=>{
    if(progress.lengthComputable){
      uploadProgress.value=Math.min(100,Math.round(progress.loaded/progress.total*100))
      modelStatus.value=uploadProgress.value>=100
        ?`正在校验 ${file.name}（${uploadPosition+1}/${uploadQueue.length}）…`
        :`正在上传 ${file.name}（${uploadPosition+1}/${uploadQueue.length}）… ${uploadProgress.value}%`
    }
  }
  request.onload=()=>{
    if(uploadRequest!==request) return
    const data=request.response||{}
    if(request.status<200||request.status>=300){
      modelStatus.value=data.error||'模型上传失败，请查看后端日志。'
      resetUploadQueue()
    }else{
      availableModels.value=data.models||availableModels.value
      modelExtensions.value=data.model_extensions?.length?data.model_extensions:modelExtensions.value
      lastUploadedName=data.uploaded||file.name
      uploadPosition+=1
      uploadRequest=null
      beginNextUpload()
    }
  }
  request.onerror=()=>{
    if(uploadRequest!==request) return
    modelStatus.value='上传失败，请检查后端服务和网络连接'
    resetUploadQueue()
  }
  request.onabort=()=>{
    if(uploadRequest!==request) return
    modelStatus.value=uploadCancelConfirmed
      ?'已取消上传，临时文件正在清理'
      :'上传连接已中断；若文件已发送完成，后端可能仍会保存该模型'
    resetUploadQueue()
  }
  request.send(file)
}
function finishUploadQueue(){
  const entry=availableModels.value.find(model=>
    (model.uploaded_parts||[model.name]).some(name=>
      name.toLowerCase()===String(lastUploadedName).toLowerCase()))
  if(!entry){
    selectedModel.value=''
    modelStatus.value='分片已上传，但尚未找到首分片，请继续上传缺少的分片'
    notify('分片模型尚未完整。')
  }else{
    selectedModel.value=entry.name
    modelStatus.value=entry.complete===false
      ?'分片尚未上传完整，请继续上传缺少的分片'
      :'上传完成，选择该模型后点击“切换模型”'
    notify(entry.complete===false?`${selectedModel.value} 仍缺少分片`:`模型 ${selectedModel.value} 已上传。`)
  }
  resetUploadQueue()
  lastUploadedName=''
}
async function cancelModelUpload(){
  if(!uploadCancellable.value) return
  const request=uploadRequest
  const id=uploadId
  modelStatus.value='正在取消上传…'
  try {
    const response=await fetch('/api/models/upload/cancel',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id})
    })
    const data=await response.json().catch(()=>({}))
    uploadCancelConfirmed=response.ok&&Boolean(data.cancel_requested)
  } catch {
    uploadCancelConfirmed=false
  }
  if(request&&uploadRequest===request) request.abort()
}
async function switchModel(){
  if(modelSwitching.value || configDirty.value || selectedModel.value===activeModel.value) return
  modelSwitching.value=true
  modelStatus.value='正在释放旧模型并加载新模型…'
  try {
    const response=await fetch('/api/models/switch',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({model:selectedModel.value,revision:configRevision.value || undefined})
    })
    const data=await response.json().catch(()=>({}))
    if(response.status===409 && data.code==='config_conflict'){
      configConflict.value=true
      modelStatus.value=data.error || 'config.json 已被修改，请重新加载。'
      return
    }
    if(!response.ok) throw Error(data.error || '模型切换失败')
    applySettings(data)
    modelStatus.value='模型已切换'
    await status()
    notify(`已切换到 ${activeModel.value}`)
  } catch(e){
    modelStatus.value=e.message || '模型切换失败'
  } finally {
    modelSwitching.value=false
  }
}
async function finishSettings(){
  if(promptSaving.value || configSaving.value || modelSwitching.value || modelUploading.value) return
  if(!await savePrompt()) {panel.value='对话';return}
  if(await saveConfig()) settings.value.close()
  else panel.value='高级'
}
function closeSettings(){
  settings.value.close()
}
function onSettingsClose(){
  save()
}
const noteScope=ref(''), noteName=ref(''), noteBody=ref('')
const learning=ref(false), autoNotes=ref({})
const notes=ref([]), notesBusy=ref(false), notesError=ref('')
const noteQuery=ref(''), originalNote=ref('')
const rules=ref({days:[30,90,180],threshold:0.50}), extraTopics=ref('')
const versionName=ref(''), versions=ref([]), rulesStatus=ref('')
function showRules(data){
  rules.value=data
  extraTopics.value=data.topics.join('、')
}
function useVersion(item){
  editNote(versionName.value,item.body)
  versionName.value=''
}
const matchingNotes=computed(()=>notes.value.filter(row=>row.join(' ').toLowerCase().includes(noteQuery.value.trim().toLowerCase())))
function editNote(name='',body=''){
  versionName.value=""
  originalNote.value=noteName.value=name
  noteBody.value=body
  notesError.value=''
}
async function manageNotes(action='list',name=noteName.value.trim()){
  if(notesBusy.value) return
  if(action==='delete'&&!window.confirm('永久删除记忆“'+name+'”及全部历史版本？聊天原文会保留。')) return
  if(action==='versions'&&versionName.value===name){versionName.value='';return}
  rulesStatus.value=''
  versionName.value=''
  notesBusy.value=true
  notesError.value=''
  if(action==='list') notes.value=[]
  try {
    const response=await fetch('/api/notes',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({action,scope:noteScope.value,name,original:originalNote.value,body:noteBody.value.trim(),enabled:!learning.value,
        rules:action==='rules'?{...rules.value,topics:extraTopics.value.split(/[、,，\s]+/).filter(Boolean)}:undefined})
    })
    if(!response.ok){
      notesError.value=(await response.json()).error
      return
    }
    const data=await response.json()
    if(action==='versions'){
      versionName.value=name
      versions.value=data.versions
      return
    }
    if(action==='rules'){
      showRules(data.rules)
      rulesStatus.value='已保存'
      return
    }
    if(action==='list' && !noteScope.value) showRules(data.rules)
    notes.value=data.rows
    learning.value=data.enabled
    autoNotes.value=data.automatic
    if(action==='save'||(action==='delete'&&name===originalNote.value)) editNote()
    if(action==='save') noteQuery.value=''
  }catch{
    notesError.value='记忆库读写失败，请检查本地服务和会话是否存在。'
  }finally{notesBusy.value=false}
}
async function openSettings(){
  noteScope.value=current.value?.id || ''
  editNote()
  noteQuery.value=''
  manageNotes()
  settings.value.showModal()
  await Promise.all([loadPrompt(),loadSettings()])
}
function resetSettings(){
  prefs.value.temperature=0.7
  prefs.value.limit=2048
}
onMounted(()=>{loadChats(); status(); loadPrompt(); loadSettings(); setInterval(status,30000)})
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
  if(deletingChatIds.value.has(chat.id)||deletedChatIds.has(chat.id)) return
  if(!confirm('确定删除这段对话吗？')) return
  deletingChatIds.value.add(chat.id)
  if(active.value===chat.id){
    const running=activeRun
    controller?.abort()
    if(running) await running
  }
  try {
    await sessions('delete',{id:chat.id})
  } catch {
    deletingChatIds.value.delete(chat.id)
    try {
      chat._recreate=true
      await sessions('save',chat)
    }
    catch { notify('删除失败，对话也未能重新保存。') }
    finally { delete chat._recreate }
    return notify('删除失败，请检查后端服务。')
  }
  deletingChatIds.value.delete(chat.id)
  deletedChatIds.add(chat.id)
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
  if(!ready.value || active.value || currentDeleting.value || (!retry&&!text)) return
  if(!current.value){
    id.value=makeLocalId('chat')
    chats.value.unshift({id:id.value,messages:[]})
  }
  const chat=current.value
  chats.value=[chat,...chats.value.filter(c=>c.id!==chat.id)]
  const knowledge=knowledgeId.value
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
  activeRun=new Promise(resolve=>{finishActiveRun=resolve})
  await nextTick()
  resize()
  scroll()
  let sessionConflict=false
  try {
    const saved=await sessions('save',{id:chat.id,_revision:chat._revision,memory:chat.memory,
      messages:[...list.slice(0,-1),{...answer,error:'生成中断，可重新生成。'}]})
    chat._revision=saved.revision
    const res=await fetch('/api/chat',{
      method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
      body:JSON.stringify({id:chat.id,knowledge,messages,memory:chat.memory,temperature:prefs.value.temperature,limit:prefs.value.limit})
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
        if(event.sources) answer.sources=event.sources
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
    if(e.status===409&&e.code==='session_conflict'){
      sessionConflict=true
      answer.error='该对话已在其他页面更新或删除，请刷新页面后继续。'
    }else{
      answer.error=controller.signal.aborted?'已停止生成':e instanceof TypeError?'无法连接本地模型，请检查服务。':e.message
    }
  } finally {
    if(!sessionConflict&&!deletingChatIds.value.has(chat.id)&&!deletedChatIds.has(chat.id)){
      try {
        const saved=await sessions('save',chat)
        chat._revision=saved.revision
      }catch(e){
        if(e.status===409&&e.code==='session_conflict'){
          answer.error='该对话已在其他页面更新或删除，当前回复尚未保存，请刷新页面。'
          notify('对话在生成期间被其他页面更新或删除，请刷新后继续。')
        }else notify('对话未保存，请检查后端服务和文件权限。')
      }
    }
    active.value=null
    finishActiveRun?.()
    finishActiveRun=null
    activeRun=null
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
    <button class="library-link" title="知识库 · 上传 PDF" @click="library.open()"><PhBooks/><span class="side-label">知识库 · 上传 PDF</span></button>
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
      <Knowledge ref="library" v-model="knowledgeId"/>
      <button class="theme" title="切换明暗主题" @click="prefs.dark=!prefs.dark;save()"><PhSun v-if="prefs.dark"/><PhMoon v-else/></button>
      <section v-if="info" class="info" @click.stop>
        <strong><PhCpu/>{{model?.name || '服务未连接'}}</strong>
        <p v-if="model">上下文 {{model.context.toLocaleString()}} tokens · 结构化记忆</p>
        <p v-else>请启动 backend/main.py</p>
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
            <details v-if="m.sources?.length" class="kb-sources">
              <summary>检索片段 · {{m.sources.length}}</summary>
              <p v-for="(source,n) in m.sources" :key="n">
                <b>{{source.name}} · 第 {{source.page}} 页</b><br>{{source.body}}
              </p>
            </details>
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
        <textarea ref="input" rows="2" v-model="draft" @keydown="key" @input="resize"
          :disabled="currentDeleting" :placeholder="currentDeleting?'正在删除会话…':'输入消息，开始对话…'" aria-label="输入消息"></textarea>
        <div class="tools">
          <button @click="openSettings"><PhSlidersHorizontal/>设置</button>
          <button class="send" v-if="active" title="停止生成" :disabled="currentDeleting" @click="controller.abort()"><PhStop weight="fill"/></button>
          <button class="send" v-else title="发送" :disabled="currentDeleting || !ready || !draft.trim()" @click="send()"><PhArrowUp weight="bold"/></button>
        </div>
      </div>
    </div>
    <footer>内容由 AI 生成，请仔细甄别</footer>
  </main>
  <dialog ref="settings" class="settings-dialog" @close="onSettingsClose">
    <strong>设置<button title="关闭" @click="closeSettings"><PhX/></button></strong>
    <div class="setting-tabs">
      <button v-for="tab in ['对话','记忆','模型','高级']" :key="tab" :aria-pressed="tab===panel" @click="panel=tab">{{tab}}</button>
    </div>
    <div class="setting-content">
    <section v-show="panel==='对话'">
    <section class="prompt-field">
      <div class="section-heading"><span>系统提示词</span><small>{{promptHint}}</small></div>
      <textarea v-model="systemPrompt" spellcheck="false"
        @input="markPromptDirty"
        placeholder="留空则不发送系统提示词"></textarea>
      <div class="section-actions">
        <button v-if="promptConflict" @click="loadPromptForce(true)">重新加载提示词</button>
        <button @click="savePrompt" :disabled="!promptDirty || promptSaving || promptTooLarge">
          {{promptSaving ? '正在保存…' : '保存提示词'}}
        </button>
      </div>
    </section>
    <div class="generation">
      <label>温度 <output>{{prefs.temperature}}</output><input type="range" min="0" max="2" step="0.1" v-model.number="prefs.temperature"></label>
      <label>最大输出 <output>{{prefs.limit}} tokens</output><input type="range" min="128" max="4096" step="128" v-model.number="prefs.limit"></label>
    </div>
    <button class="reset-generation" @click="resetSettings">恢复默认参数</button>
    <button class="library-link" @click="library.open()"><PhBooks/>知识库 · 上传 PDF</button>
    </section>
    <section v-show="panel==='记忆'" class="prompt-field notes">
      <div class="section-heading"><span>记忆管理</span>
        <select v-model="noteScope" :disabled="notesBusy" @change="editNote();noteQuery='';manageNotes()">
          <option v-if="current" :value="current.id">工作记忆 · 当前会话</option>
          <option value="">长期记忆 · 所有会话</option>
        </select>
      </div>
      <div class="section-actions" v-if="!noteScope">
        <button :disabled="notesBusy" @click="manageNotes('list')">刷新</button>
        <button :disabled="notesBusy" :aria-pressed="learning" @click="manageNotes('configure')">
          自动学习与调用 · {{learning?'已开启':'已关闭'}}
        </button>
      </div>
      <small>{{noteScope?'随当前会话删除。':'跨会话共享，请勿保存敏感信息。'}}</small>
      <details v-if="!noteScope" class="memory-rules" @input="rulesStatus=''">
        <summary>学习类别、保留时间和召回阈值</summary>
        <label>额外学习类别
          <input v-model="extraTopics" placeholder="如 饮食偏好、运动习惯" :disabled="notesBusy">
        </label>
        <small>在内置 13 类之外添加，逗号分隔，最多 20 个。移除类别不会删除已有记忆。</small>
        <div class="durations">
          <label v-for="(band,i) in ['70–79 分','80–89 分','90–100 分']" :key="band">{{band}} · 天
            <input v-model.number="rules.days[i]" type="number" min="1" max="3650" :disabled="notesBusy">
          </label>
        </div>
        <small>仅影响新学习或再次确认的自动记忆。手动记忆不过期。</small>
        <label>长期记忆相关性阈值 <output>{{rules.threshold.toFixed(2)}}</output>
          <input type="range" min="0" max="1" step="0.01" v-model.number="rules.threshold" :disabled="notesBusy">
        </label>
        <small>越高越严格。称呼、回答语言、回答风格、计量单位始终优先，仍受总预算限制。</small>
        <div class="section-actions"><small>{{rulesStatus}}</small><button :disabled="notesBusy" @click="manageNotes('rules')">保存规则</button></div>
      </details>
      <input type="search" v-model="noteQuery" placeholder="搜索记忆名称或内容" aria-label="搜索记忆">
      <small v-if="!matchingNotes.length&&!notesBusy">{{noteQuery?'没有匹配的记忆':'暂无记忆'}}</small>
      <div style="max-height:22vh;overflow:auto">
      <template v-for="[name,body] in matchingNotes" :key="name">
      <div class="note-row" :class="{selected:originalNote===name}">
        <button :disabled="notesBusy" @click="editNote(name,body)"><b>{{name}}</b> {{body}}
          <small v-if="Object.hasOwn(autoNotes,name)">自动 · {{autoNotes[name].score}} 分 · {{new Date(autoNotes[name].expires*1000).toLocaleDateString()}} 到期</small>
        </button>
        <button :disabled="notesBusy" @click="editNote(name,body)">编辑</button>
        <button :disabled="notesBusy" :aria-expanded="versionName===name" @click="manageNotes('versions',name)">历史</button>
        <button :disabled="notesBusy" @click="manageNotes('delete',name)">删除</button>
      </div>
      <div v-if="versionName===name" class="versions">
        <small v-if="!versions.length">暂无历史版本</small>
        <small v-else>选择旧内容后，点击下方「保存修改」恢复为手动记忆。</small>
        <div v-for="(item,i) in versions" :key="i" class="note-row">
          <span><small>{{new Date(item.saved*1000).toLocaleString()}} · {{item.automatic?'自动':'手动'}} · {{item.old_name}}</small>{{item.body}}</span>
          <button :disabled="notesBusy" @click="useVersion(item)">使用此版</button>
        </div>
      </div>
      </template>
      </div>
      <input v-model="noteName" maxlength="48" placeholder="名称，如回答语言" :disabled="notesBusy">
      <textarea v-model="noteBody" maxlength="400" placeholder="输入记忆内容，或点击已有条目编辑" :disabled="notesBusy"></textarea>
      <div class="section-actions">
        <small v-if="notesError" aria-live="polite">{{notesError}}</small>
        <button v-if="originalNote" :disabled="notesBusy" @click="editNote()">取消编辑</button>
        <button :disabled="notesBusy||!noteName.trim()||!noteBody.trim()" @click="manageNotes('save')">{{originalNote?'保存修改':'新增记忆'}}</button>
      </div>
    </section>
    <section v-show="panel==='高级'">
    <div class="config-title">
      <span>本地服务</span>
      <small>{{configStatus || `当前 ${configActiveNetwork.host}:${configActiveNetwork.port} · ${configActiveContext.toLocaleString()} tokens`}}</small>
    </div>
    <div class="network-grid">
      <label>监听地址
        <input type="text" v-model.trim="serverConfig.host" @input="markConfigDirty"
          :disabled="configSaving||modelUploading" placeholder="127.0.0.1">
      </label>
      <label>后端端口
        <input type="number" min="1024" max="65535" v-model.number="serverConfig.port"
          @input="markConfigDirty" :disabled="configSaving||modelUploading">
      </label>
      <label>前端开发端口
        <input type="number" min="1024" max="65535" v-model.number="serverConfig.frontend_port"
          @input="markConfigDirty" :disabled="configSaving||modelUploading">
      </label>
    </div>
    </section>
    <div v-show="panel==='模型'" class="model-picker">
      <span>运行模型 <small>{{modelStatus || (configDirty?'请先保存服务配置':modelAvailable?`当前 ${activeModel}`:'当前模型不可用，请重启程序')}}</small></span>
      <div>
        <select v-model="selectedModel" :disabled="modelSwitching||modelUploading||configSaving||configDirty">
          <option v-for="model in modelOptions" :key="model.name" :value="model.name">
            {{model.name}}{{model.size?` · ${formatModelSize(model.size)}`:''}}{{model.complete===false?' · 分片不完整':''}}
          </option>
        </select>
        <button @click="switchModel"
          :disabled="modelSwitching||modelUploading||configSaving||configDirty||!selectedModel||selectedModel===activeModel||!selectedModelComplete">
          {{modelSwitching?'切换中…':'切换模型'}}
        </button>
      </div>
      <div class="model-upload">
        <label class="upload-button" :class="{disabled:uploadDisabled}">
          <PhUploadSimple/>{{modelUploading?'正在上传…':'上传模型'}}
          <input type="file" multiple :accept="uploadAccept" :disabled="uploadDisabled" @change="uploadModel">
        </label>
        <small>仅支持 GGUF。分片模型请一次选中所有分片。</small>
      </div>
      <div v-if="modelUploading" class="upload-progress">
        <progress max="100" :value="uploadProgress"></progress>
        <span>{{uploadProgress}}%</span>
        <button @click="cancelModelUpload" :disabled="!uploadCancellable">
          {{uploadCancellable?'取消':'正在完成'}}
        </button>
      </div>
    </div>
    <section v-show="panel==='高级'">
    <label>上下文窗口 <output>{{serverConfig.context_size.toLocaleString()}} tokens</output>
      <input type="range" min="1024" max="131072" step="1024"
        v-model.number="serverConfig.context_size" @input="markConfigDirty" :disabled="configSaving||modelUploading">
    </label>
    <label>单张记忆卡上限 <output>{{serverConfig.summary_tokens}} tokens</output>
      <input type="range" min="128" max="4096" step="64"
        v-model.number="serverConfig.summary_tokens" @input="markConfigDirty" :disabled="configSaving||modelUploading">
    </label>
    <label>历史记忆总预算 <output>{{serverConfig.memory_tokens.toLocaleString()}} tokens</output>
      <input type="range" min="256" max="8192" step="256"
        v-model.number="serverConfig.memory_tokens" @input="markConfigDirty" :disabled="configSaving||modelUploading">
    </label>
    <p v-if="configRestart" class="config-warning">网络或上下文配置已保存，重新启动程序后生效。</p>
    <div class="section-actions">
      <button v-if="configConflict" @click="loadSettings(true)">重新加载配置</button>
      <button @click="saveConfig" :disabled="!configDirty || configSaving || modelUploading">
        {{configSaving ? '正在保存…' : '保存服务配置'}}
      </button>
    </div>
    </section>
    </div>
    <div class="tools dialog-tools">
      <button class="new" @click="finishSettings" :disabled="promptSaving || configSaving || modelUploading">完成</button>
    </div>
  </dialog>
  <div v-if="notice" role="alert">{{notice}}</div>
</div>
</template>
