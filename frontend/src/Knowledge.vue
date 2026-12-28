<script setup>
import { computed, ref, onUnmounted, nextTick } from 'vue'
import { PhBooks, PhX, PhUploadSimple, PhPencilSimple, PhTrash, PhEye, PhArrowsClockwise } from '@phosphor-icons/vue'

const selected = defineModel()
const modal = ref()
const query = ref('')
const preview = ref()
const pdf = ref('')
const parts = ref([])
const title = ref('')
function releasePreview(){
  if(pdf.value) URL.revokeObjectURL(pdf.value)
  pdf.value=''
  parts.value=[]
}
onUnmounted(releasePreview)
const bases = ref([])
const documents = ref([])
const name = ref('')
const pending = ref(null)
const busy = ref('')
const error = ref('')
const success = ref('')
function open() {
  query.value=''
  modal.value.showModal()
  run('list')
}
defineExpose({open})
const current = computed(() => bases.value.find(b => b.id === selected.value))
const files = computed(() => documents.value.filter(d => d.base === selected.value))
const visible = computed(()=>files.value.filter(d=>d.name.toLowerCase().includes(query.value.trim().toLowerCase())))

async function run(action, file=null, doc=null) {
  if (busy.value) return
  const target=doc || current.value
  let label=name.value.trim()
  if(action.startsWith('rename')){
    const value=window.prompt(doc?'文档名称':'知识库名称',target.name)
    if(!value?.trim()) return
    label=value.trim()
    if(doc && !/\.pdf$/i.test(label)) label+='.pdf'
  }
  if(action.startsWith('delete') && !window.confirm(doc?
    '删除“'+doc.name+'”及其原件和索引？无法撤销。':
    '删除知识库“'+target.name+'”及其中的 '+files.value.length+' 份文档？无法撤销。')) return
  error.value = ''
  success.value = ''
  busy.value = {list:'正在读取…',create:'正在创建…',upload:'正在提取文字并建立索引，请稍候…'}[action] || '正在处理…'
  try {
    const body = {action, base:selected.value, name:label, doc:doc?.id}
    if (file && file.size > 20*1024*1024) throw Error('文件超过 20 MB，请分拆后上传。')
    const url = file ? '/api/knowledge/upload?' + new URLSearchParams({base:selected.value,name:file.name,...(doc?{replace:doc.id}:{})}) : '/api/knowledge'
    const response = await fetch(url, {
      method:'POST', headers:{'Content-Type':file?'application/pdf':'application/json'}, body:file || JSON.stringify(body)
    })
    if(action==='preview' && response.ok){
      title.value=doc.name
      if(response.headers.get('content-type')?.startsWith('application/pdf'))
        pdf.value=URL.createObjectURL(await response.blob())
      else parts.value=(await response.json()).parts
      preview.value.showModal()
      return
    }
    const data = await response.json()
    if (!response.ok) throw Error(data.error || '操作失败。')
    bases.value = data.bases
    documents.value = data.docs
    selected.value = data.bases.some(b=>b.id===data.base) ? data.base : ''
    query.value=''
    if (action === 'create') name.value = ''
    if (file) {
      if (pending.value === file) pending.value = null
      success.value = '已入库 · ' + file.name
    }
    return true
  } catch (e) {
    error.value = e instanceof SyntaxError || e instanceof TypeError ? '无法访问知识库，请检查本地服务。' : e.message
  } finally {
    busy.value = ''
  }
}
async function createBase(){
  if (!name.value.trim() || !await run('create')) return
  await nextTick()
  if (pending.value && current.value) await run('upload',pending.value)
}
function upload(event, doc=null) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  error.value=success.value=''
  if (!file.size || file.size>20*1024*1024 || !/\.pdf$/i.test(file.name)){
    error.value='请选择非空且不超过 20 MB 的 PDF。'
    return
  }
  if (!current.value || (pending.value && !doc)) {
    pending.value=file
    if (!name.value.trim() && !current.value) name.value=file.name.slice(0,-4).trim().slice(0,60)
    return
  }
  if (!doc || window.confirm('用“'+file.name+'”替换“'+doc.name+'”并重建索引？')) run('upload',file,doc)
}
</script>

<template>
  <button class="kb-trigger" :class="{enabled:current}" aria-haspopup="dialog"
    :title="current ? '当前知识库 · '+current.name : '知识库 · 上传 PDF'"
    :aria-label="current ? '知识库，已选 '+current.name : '打开知识库'" @click="open">
    <PhBooks/>
  </button>
  <dialog ref="modal" class="kb" @cancel="busy && $event.preventDefault()" @close="pending=null;name=''">
    <strong><PhBooks/>知识库<button aria-label="关闭" :disabled="!!busy" @click="modal.close()"><PhX/></button></strong>
    <form @submit.prevent="createBase">
      <input v-model="name" maxlength="60" placeholder="新知识库名称" aria-label="知识库名称" :disabled="!!busy">
      <button class="primary" :disabled="!!busy || !name.trim()">{{pending?'新建并上传':'新建'}}</button>
    </form>
    <div class="bar" v-if="bases.length">
      <select aria-label="当前知识库" v-model="selected" :disabled="!!busy" @change="error=success=query=''">
        <option value="">不使用知识库</option>
        <option v-for="b in bases" :key="b.id" :value="b.id">{{b.name}}</option>
      </select>
      <button v-if="current" title="重命名知识库" :disabled="!!busy" @click="run('rename')"><PhPencilSimple/></button>
      <button v-if="current" title="删除知识库" :disabled="!!busy" @click="run('delete')"><PhTrash/></button>
    </div>
    <label class="drop pick" :class="{inactive:busy}"><PhUploadSimple/>{{pending?'重新选取 PDF':'上传 PDF'}}
      <input type="file" aria-label="上传 PDF" :disabled="!!busy" accept=".pdf,application/pdf" @change="upload($event)">
    </label>
    <div v-if="pending" class="pending">
      <span>待上传 · {{pending.name}}</span>
      <button v-if="current" class="primary" :disabled="!!busy" @click="run('upload',pending)">上传到当前库</button>
      <button :disabled="!!busy" @click="pending=null;error=''">取消</button>
    </div>
    <small v-if="!current">{{pending?'点击「新建并上传」'+(bases.length?'，或选择已有知识库。':'。'):'可先选 PDF，再新建或选择知识库。'}}</small>
    <template v-else>
      <p v-if="success" role="status">{{success}}</p>
      <small>每份最多 20 MB、500 页。扫描件请先识别文字。</small>
      <div class="bar"><b>已上传文档 · {{files.length}}</b>
        <input v-if="files.length" type="search" v-model="query" placeholder="搜索文件名" aria-label="搜索文件名">
      </div>
      <div class="files">
        <small v-if="!visible.length">{{query?'没有匹配的文档':'暂无文档'}}</small>
        <div v-for="doc in visible" :key="doc.id">
          <span>{{doc.name}}<small>{{doc.pages}} 页 · {{doc.chunks}} 个片段</small></span>
          <button title="查看文档" :disabled="!!busy" @click="run('preview',null,doc)"><PhEye/></button>
          <button title="重命名文档" :disabled="!!busy" @click="run('rename_doc',null,doc)"><PhPencilSimple/></button>
          <label class="pick" title="替换 PDF"><PhArrowsClockwise/>
            <input type="file" aria-label="替换 PDF" :disabled="!!busy" accept=".pdf,application/pdf" @change="upload($event,doc)">
          </label>
          <button title="删除文档" :disabled="!!busy" @click="run('delete_doc',null,doc)"><PhTrash/></button>
        </div>
      </div>
    </template>
    <p v-if="busy" role="status">{{busy}}</p>
    <p v-if="error" class="error">{{error}}</p>
    <small>选择将应用于本窗口后续提问，刷新后恢复为不使用。</small>
    <button v-if="!pending" class="primary done" :disabled="!!busy" @click="modal.close()">完成</button>
    <dialog ref="preview" class="preview" @close="releasePreview">
      <strong>{{title}}<button aria-label="关闭预览" @click="preview.close()"><PhX/></button></strong>
      <template v-if="pdf">
        <a :href="pdf" :download="title">下载原件</a>
        <iframe :src="pdf" :title="title"/>
      </template>
      <template v-else>
        <small>旧文档未保存原件，以下为提取的文字片段。</small>
        <p v-for="(part,i) in parts" :key="i"><b>第 {{part.page}} 页</b> {{part.body}}</p>
      </template>
    </dialog>
  </dialog>
</template>

<style scoped>
.kb-trigger{margin-left:auto;color:var(--soft);flex-shrink:0}
.kb-trigger svg{width:22px;height:22px}
.enabled{background:var(--tint);color:var(--accent)}
.pick{position:relative;display:flex;align-items:center;justify-content:center;gap:8px;margin:0;padding:7px;border-radius:9px;overflow:hidden}
.pick svg{width:20px;height:20px}
.kb .pick input[type=file]{position:absolute;inset:0;width:100%;height:100%;padding:0;margin:0;opacity:0;cursor:pointer}
.pick:focus-within{outline:2px solid var(--accent)}
.pick:hover{background:var(--hover)}
.inactive{opacity:.5}
.pending{display:flex;gap:6px;align-items:center}
.pending span{flex:1;min-width:0;overflow-wrap:anywhere}
.preview{width:min(1000px,94vw);max-height:92dvh;overflow-wrap:anywhere}
.preview iframe{width:100%;height:70dvh;border:0}
.preview a{display:inline-block;margin:10px 0;color:var(--soft)}
.drop{background:var(--tint);color:var(--fg)}
.drop{width:100%;margin:18px 0 8px;padding:18px;border:1px dashed var(--accent)}
.kb p{overflow-wrap:anywhere}
dialog.kb{width:min(480px,94vw);max-height:90dvh;overflow:auto;color:var(--fg);font-size:14px}
form,.bar{display:flex;align-items:center;gap:10px;justify-content:space-between;margin-top:18px}
.kb input:not([hidden]),select{font:inherit;color:inherit;background:var(--side);border:1px solid var(--line);border-radius:9px;padding:10px;margin:0;min-width:0;width:100%}
.kb .bar input[type=search]{width:48%;padding:7px}
.primary{background:var(--fg);color:var(--bg);padding:10px 17px;flex-shrink:0}
button:disabled{opacity:.5;cursor:default}
small{display:block;color:var(--soft);margin-top:5px}
.files{max-height:30vh;overflow:auto;margin:12px 0 18px}
.files div{display:flex;align-items:center;border-bottom:1px solid var(--line);padding:10px 0;overflow-wrap:anywhere}
.files span{flex:1;min-width:0}
.done{margin:18px 0 0 auto}
</style>
