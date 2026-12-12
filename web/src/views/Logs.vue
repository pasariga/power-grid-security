<script setup>
import { computed, onMounted, reactive, ref } from 'vue';
import { ClipboardList, RefreshCw, Search, TriangleAlert } from 'lucide-vue-next';
import LogsTable from '../components/LogsTable.vue';
import PageNav from '../components/PageNav.vue';
import { alertKinds, anomalies, integer, time, usePagination } from '../data.js';

const mode = ref('logs');
const initialFilters = { q: '', protocol: '', result: '', anomaly: '', start: '', end: '' };
const filters = reactive({ ...initialFilters });
const applied = ref({ ...filters });
const categories = computed(() => mode.value === 'alerts' ? alertKinds : anomalies);
const { data, busy, error, load } = usePagination(() => '/' + mode.value);
const filterError = ref('');

function switchMode(next) {
  if (next === mode.value) return;
  mode.value = next;
  filters.anomaly = '';
  Object.assign(data, { items: [], page: 1, total: 0 });
  search();
}
function search() {
  if (filters.start && filters.end && filters.start > filters.end) {
    filterError.value = '结束时间需晚于或等于开始时间。';
    return;
  }
  filterError.value = '';
  applied.value = { ...filters };
  return load(applied.value);
}
function reset() {
  Object.assign(filters, initialFilters);
  search();
}
onMounted(search);
</script>

<template>
  <div class="page-heading">
    <div><h1>安全日志与告警</h1><p>按时间、地址和协议追踪白名单决策及滑动窗口告警。</p></div>
    <button class="btn" type="button" :disabled="busy" @click="search"><RefreshCw :size="15" /> 刷新记录</button>
  </div>
  <section class="panel table-panel">
    <div class="panel-heading tabs-heading">
      <div class="segments" aria-label="选择记录类型">
        <button type="button" :aria-pressed="mode === 'logs'" @click="switchMode('logs')"><ClipboardList :size="16" /> 报文过滤日志</button>
        <button type="button" :aria-pressed="mode === 'alerts'" @click="switchMode('alerts')"><TriangleAlert :size="16" /> 异常访问告警</button>
      </div>
    </div>
    <form class="filter-bar logs-filters" @submit.prevent="search">
      <label class="field search-field"><span>IP 地址</span><span class="input-icon"><Search :size="15" /><input v-model="filters.q" placeholder="源或目的 IP 地址"></span></label>
      <label class="field"><span>传输层协议</span><select v-model="filters.protocol"><option value="">全部协议</option><option>TCP</option><option>UDP</option></select></label>
      <label class="field"><span>过滤结果</span><select v-model="filters.result"><option value="">全部结果</option><option value="allow">允许</option><option value="deny">拒绝</option></select></label>
      <label class="field"><span>异常类型</span><select v-model="filters.anomaly">
        <option value="">全部分类</option><option v-for="(label, value) in categories" :key="value" :value="value">{{ label }}</option>
      </select></label>
      <label class="field"><span>开始时间</span><input v-model="filters.start" type="datetime-local"></label>
      <label class="field"><span>结束时间</span><input v-model="filters.end" type="datetime-local"></label>
      <button class="btn primary" type="submit" :disabled="busy">查询</button>
      <button class="btn" type="button" @click="reset">重置</button>
    </form>
    <p v-if="error || filterError" class="notice error inset" role="alert">{{ error || filterError }}</p>
    <p v-if="mode === 'alerts'" class="table-note">按源 IP 与过滤结果聚合高频行为。窗口内的已授权流量仍按白名单放行。</p>
    <LogsTable v-if="mode === 'logs'" :rows="data.items" :busy="busy" />
    <div v-else class="table-wrap">
      <table :aria-busy="busy">
        <thead><tr>
          <th scope="col">告警时间</th><th scope="col">源 IP</th><th scope="col">目的 IP</th>
          <th scope="col">协议</th><th scope="col">告警类型</th><th scope="col">过滤结果</th>
          <th scope="col">触发时窗口计数</th><th scope="col">批任务</th>
        </tr></thead>
        <tbody>
          <tr v-for="row in data.items" :key="row.id">
            <td class="mono">{{ time(row.timestamp) }}</td><td class="mono">{{ row.src_ip }}</td><td class="mono">{{ row.dst_ip }}</td>
            <td><span class="protocol">{{ row.protocol }}</span></td>
            <td><span class="tag" :class="row.result === 'allow' ? 'amber' : 'negative'">{{ alertKinds[row.kind] ?? row.kind }}</span></td>
            <td>{{ row.result === 'allow' ? '允许' : '拒绝' }}</td>
            <td class="mono">{{ integer(row.count) }} 条 / {{ row.window_seconds }} s</td><td class="mono">{{ row.batch_id ?? '—' }}</td>
          </tr>
          <tr v-if="!data.items.length"><td colspan="8" class="empty-cell">{{ busy ? '正在载入…' : '暂无符合条件的告警' }}</td></tr>
        </tbody>
      </table>
    </div>
    <PageNav :data="data" @change="load(applied, $event)" />
  </section>
</template>
