<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { CloudUpload, Download, FileText, Play, RefreshCw, X } from 'lucide-vue-next';
import LogsTable from '../components/LogsTable.vue';
import PageNav from '../components/PageNav.vue';
import { algorithms, anomalies, batchStates, integer, percent, request, usePagination } from '../data.js';

const algorithm = ref('hash');
const filename = ref(null);
const upload = ref(null);
const fileInput = ref(null);
const jobs = ref([]);
const active = ref(null);
const busy = ref(false);
const dragging = ref(false);
const error = ref('');
const outcome = ref('');
const category = ref('');
const { data, busy: logsBusy, error: logError, load } = usePagination('/logs');
const running = computed(() => ['queued', 'running'].includes(active.value?.status));
const progress = computed(() => active.value?.total ? Math.min(1, active.value.processed / active.value.total) : Number(active.value?.status === 'complete'));
let timer;
let generation = 0;

function choose(file) {
  upload.value = file ?? null;
  filename.value = file?.name ?? null;
}
function clearFile() {
  choose(null);
  fileInput.value.value = '';
}
function drop(event) {
  dragging.value = false;
  choose(event.dataTransfer.files[0]);
}
async function history() {
  jobs.value = await request('/batches');
}
function loadLogs(page = 1) {
  return load({ batch_id: active.value.id, result: outcome.value, anomaly: category.value }, page);
}
async function poll(id, current) {
  try {
    const job = await request('/batches/' + id);
    if (current !== generation) return;
    active.value = job;
    if (job.status === 'queued' || job.status === 'running') {
      timer = setTimeout(() => poll(id, current), 600);
    } else {
      await loadLogs();
      await history();
    }
  } catch (exception) {
    if (current === generation) error.value = exception.message;
  }
}
function select(job) {
  clearTimeout(timer);
  active.value = job;
  outcome.value = '';
  category.value = '';
  error.value = '';
  Object.assign(data, { items: [], page: 1, total: 0 });
  poll(job.id, ++generation);
}
async function run() {
  if (!upload.value) return;
  busy.value = true;
  error.value = '';
  const body = new FormData();
  body.append('file', upload.value);
  body.append('algorithm', algorithm.value);
  try {
    const job = await request('/batches', { method: 'POST', data: body });
    select(job);
    clearFile();
    await history();
  } catch (exception) {
    error.value = exception.message;
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  try {
    await history();
    if (!active.value && jobs.value.length) select(jobs.value[0]);
  } catch (exception) {
    error.value = exception.message;
  }
});
onUnmounted(() => {
  generation++;
  clearTimeout(timer);
});
</script>

<template>
  <div class="page-heading">
    <div><h1>批量报文检测</h1><p>提交 CSV 数据集，按固定策略版本过滤并生成可分页查询的日志。</p></div>
    <a class="btn" href="/api/sample/packets" download><Download :size="16" /> 下载配套数据集</a>
  </div>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>
  <div class="check-grid">
    <section class="panel task-panel">
      <div class="panel-heading"><div><h2>导入数据集</h2><p>选择包含时间戳和五元组字段的 CSV 文件</p></div></div>
      <form class="panel-body" @submit.prevent="run">
        <label
          class="dropzone" :class="{ dragging }"
          @dragenter.prevent="dragging = true" @dragover.prevent @dragleave.prevent="dragging = false" @drop.prevent="drop"
        >
          <input ref="fileInput" class="sr-only" type="file" aria-label="报文 CSV 文件" accept=".csv,text/csv" @change="choose($event.target.files?.[0])">
          <span class="drop-icon"><component :is="filename ? FileText : CloudUpload" :size="24" :stroke-width="1.6" /></span>
          <strong>{{ filename || '点击选择或拖入 CSV 文件' }}</strong>
          <small v-if="upload">{{ integer(upload.size) }} 字节</small><small v-else>支持 UTF-8 编码的报文数据</small>
        </label>
        <button v-if="upload" class="mini-action text-action clear-file" type="button" @click="clearFile"><X :size="13" /> 移除文件</button>
        <label class="field">
          <span>匹配算法</span>
          <select v-model="algorithm" name="algorithm"><option v-for="(label, value) in algorithms" :key="value" :value="value">{{ label }}</option></select>
        </label>
        <div class="actions form-actions">
          <button class="btn primary" type="submit" :disabled="!upload || busy || running"><Play :size="16" /> {{ busy ? '正在提交…' : '执行批量检测' }}</button>
        </div>
      </form>
    </section>

    <section class="panel task-panel" aria-labelledby="batch-result-heading">
      <div class="panel-heading">
        <div><h2 id="batch-result-heading">处理进度</h2><p>统计随后台任务更新</p></div>
        <button v-if="active" class="btn btn-icon" type="button" aria-label="刷新批任务" title="刷新" @click="select(active)"><RefreshCw :size="16" /></button>
      </div>
      <div v-if="active" class="panel-body">
        <div class="batch-meta">
          <strong>{{ active.filename }}</strong>
          <span class="tag" :class="active.status === 'complete' ? 'positive' : active.status === 'failed' ? 'negative' : 'blue'">{{ batchStates[active.status] ?? active.status }}</span>
        </div>
        <div class="progress">
          <progress :value="progress" max="1" aria-label="批处理进度"></progress>
          <span>{{ percent(progress, 0) }}</span>
        </div>
        <p class="text-muted progress-caption">{{ integer(active.processed) }} / {{ integer(active.total) }} 条 · {{ algorithms[active.algorithm] }} · 策略版本 {{ active.version }}</p>
        <p v-if="active.error" class="notice error" role="alert">{{ active.error }}</p>
        <dl class="detail-grid">
          <div><dt>允许转发</dt><dd class="positive-text">{{ integer(active.allowed) }}</dd></div>
          <div><dt>拒绝转发</dt><dd class="negative-text">{{ integer(active.denied) }}</dd></div>
          <div><dt>异常告警</dt><dd>{{ integer(active.alerts) }}</dd></div>
          <div><dt>批处理耗时</dt><dd>{{ integer(Math.round(active.elapsed_ms ?? 0)) }} ms</dd></div>
        </dl>
      </div>
      <div v-else class="empty-state">
        <span class="empty-icon"><FileText :size="27" :stroke-width="1.4" /></span><strong>尚无批处理任务</strong>
        <p>选择报文 CSV 后开始批量检测。</p>
      </div>
    </section>
  </div>
  <section v-if="jobs.length" class="panel task-panel">
    <div class="panel-heading"><div><h2>最近任务</h2><p>选择任务查看对应过滤结果</p></div></div>
    <div class="panel-body job-list">
      <button v-for="job in jobs" :key="job.id" class="job-button" type="button" :aria-pressed="active?.id === job.id" @click="select(job)">
        <FileText :size="15" /><span>{{ job.filename }}</span><small>#{{ job.id }}</small><strong>{{ batchStates[job.status] }}</strong>
      </button>
    </div>
  </section>
  <section v-if="active && !running" class="panel table-panel">
    <div class="panel-heading">
      <div><h2>批量过滤结果</h2><p>任务 #{{ active.id }} · {{ active.filename }}</p></div>
      <label class="field inline-field"><span>过滤结果</span><select v-model="outcome" @change="loadLogs()"><option value="">全部</option><option value="allow">允许</option><option value="deny">拒绝</option></select></label>
    </div>
    <div v-if="active.categories?.length" class="table-note category-strip" aria-label="按异常分类筛选">
      <button type="button" class="btn small" :aria-pressed="category === ''" @click="category = ''; loadLogs()">全部分类</button>
      <button v-for="item in active.categories" :key="item.name" type="button" class="btn small"
        :aria-pressed="category === item.name" @click="category = item.name; loadLogs()">
        {{ anomalies[item.name] ?? item.name }} <strong class="numeric">{{ integer(item.count) }}</strong>
      </button>
    </div>
    <p v-if="logError" class="notice error inset" role="alert">{{ logError }}</p>
    <LogsTable :rows="data.items" :busy="logsBusy" />
    <PageNav :data="data" @change="loadLogs" />
  </section>
</template>
