<script setup>
import { computed, onMounted, ref } from 'vue';
import {
  Activity, ArrowRight, Ban, CircleCheck, Percent, RefreshCw, ShieldCheck,
  TriangleAlert,
} from 'lucide-vue-next';
import ChartView from '../components/ChartView.vue';
import LogsTable from '../components/LogsTable.vue';
import NetworkTopology from '../components/NetworkTopology.vue';
import { anomalies, integer, percent, request, time } from '../data.js';

const summary = ref(null);
const loading = ref(false);
const error = ref('');
const stats = computed(() => [
  { label: '已处理报文', value: integer(summary.value?.processed), icon: Activity, hint: '单条与批量合计', tone: 'blue' },
  { label: '允许转发', value: integer(summary.value?.allowed), icon: CircleCheck, hint: '命中已启用策略', tone: 'positive' },
  { label: '拒绝转发', value: integer(summary.value?.denied), icon: Ban, hint: '包含格式错误', tone: 'negative' },
  { label: '报文通过率', value: percent(summary.value?.rate), icon: Percent, hint: '允许数 / 已处理数', tone: 'blue' },
  { label: '白名单规则', value: integer(summary.value?.rules), icon: ShieldCheck, hint: summary.value ? `${integer(summary.value.active_rules)} 条已启用` : '策略总数', tone: 'blue' },
  { label: '异常报文', value: integer(summary.value?.anomalies), icon: TriangleAlert, hint: summary.value ? `${integer(summary.value.alerts)} 条合并告警` : '拒绝及高频事件', tone: 'amber' },
]);
const trend = computed(() => summary.value?.trend ?? []);
const category = computed(() => (summary.value?.categories ?? [])
  .filter(({ name, count }) => name !== 'normal' && count > 0)
  .sort((a, b) => a.count - b.count));
const trendOptions = computed(() => ({
  color: ['#16896b', '#b74645'],
  grid: { left: 12, right: 20, top: 16, bottom: 18, containLabel: true },
  tooltip: { trigger: 'axis' },
  xAxis: {
    type: 'category',
    data: trend.value.map(({ time: stamp }) => time(stamp).split(' ').at(-1).slice(0, 5)),
    boundaryGap: false,
    axisLabel: { color: '#61728b', hideOverlap: true },
    axisLine: { lineStyle: { color: '#dce4ef' } },
  },
  yAxis: {
    type: 'value', minInterval: 1,
    axisLabel: { color: '#61728b' },
    splitLine: { lineStyle: { color: '#e9eef5' } },
  },
  series: [
    { name: '允许', type: 'line', symbol: 'none', lineStyle: { width: 2 }, areaStyle: { opacity: 0.10 }, data: trend.value.map(({ allowed }) => allowed) },
    { name: '拒绝', type: 'line', symbol: 'none', lineStyle: { width: 2 }, areaStyle: { opacity: 0.07 }, data: trend.value.map(({ denied }) => denied) },
  ],
}));
const ratioOptions = computed(() => ({
  color: ['#138564', '#bb4d49'],
  tooltip: { trigger: 'item', formatter: '{b} {c} 条 · {d}%' },
  series: [{
    type: 'pie', radius: ['70%', '88%'], center: ['50%', '50%'],
    label: { show: false }, itemStyle: { borderWidth: 3, borderColor: '#fff', borderRadius: 3 },
    data: [{ name: '允许', value: summary.value?.allowed }, { name: '拒绝', value: summary.value?.denied }],
  }],
}));
const categoryOptions = computed(() => ({
  grid: { left: 8, right: 44, top: 10, bottom: 12, containLabel: true },
  xAxis: { type: 'value', show: false },
  yAxis: {
    type: 'category',
    data: category.value.map(({ name }) => anomalies[name] ?? name),
    axisTick: { show: false }, axisLine: { show: false }, axisLabel: { color: '#4e6078', interval: 0 },
  },
  tooltip: { trigger: 'axis' },
  series: [{
    type: 'bar', name: '报文数', data: category.value.map(({ count }) => count),
    barMaxWidth: 12, itemStyle: { color: '#4d72ad', borderRadius: [0, 3, 3, 0] },
    label: { show: true, position: 'right', color: '#4e6078' },
  }],
}));

async function load() {
  loading.value = true;
  error.value = '';
  try {
    summary.value = await request('/summary');
  } catch (exception) {
    error.value = exception.message;
  } finally {
    loading.value = false;
  }
}
onMounted(load);
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>安全态势总览</h1>
      <p>查看模拟通信的过滤统计、异常分布和网络拓扑。</p>
    </div>
    <button class="btn" type="button" :disabled="loading" @click="load"><RefreshCw :size="15" /> 刷新数据</button>
  </div>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>
  <div class="stat-grid" :aria-busy="loading">
    <div v-for="stat in stats" :key="stat.label" class="stat-card">
      <div class="stat-head">
        <span class="stat-icon" :class="stat.tone"><component :is="stat.icon" :size="17" :stroke-width="1.8" /></span>
        <span>{{ stat.label }}</span>
      </div>
      <strong class="numeric">{{ stat.value }}</strong>
      <small>{{ stat.hint }}</small>
    </div>
  </div>

  <div class="split-grid">
    <section class="panel">
      <div class="panel-heading">
        <div><h2>报文流量趋势</h2><p>{{ summary?.trend_scope || '按报文时间聚合' }} · 条</p></div>
        <div class="legend"><span><i class="green-dot"></i>允许</span><span><i class="red-dot"></i>拒绝</span></div>
      </div>
      <ChartView v-if="trend.length" :option="trendOptions" class="trend-chart" label="允许与拒绝报文流量趋势" />
      <div v-else class="chart-empty">{{ loading ? '正在载入统计…' : '处理报文后可查看流量趋势' }}</div>
    </section>
    <section class="panel">
      <div class="panel-heading"><div><h2>过滤结果占比</h2><p>按白名单匹配结果统计</p></div></div>
      <div v-if="summary?.processed" class="ratio-body">
        <div class="ratio-chart">
          <ChartView :option="ratioOptions" label="允许与拒绝报文占比" />
          <div class="ratio-label"><strong>{{ percent(summary.rate) }}</strong><small>通过率</small></div>
        </div>
        <dl class="ratio-details">
          <div><dt><i class="green-dot"></i>允许</dt><dd>{{ integer(summary.allowed) }}</dd></div>
          <div><dt><i class="red-dot"></i>拒绝</dt><dd>{{ integer(summary.denied) }}</dd></div>
        </dl>
      </div>
      <div v-else class="chart-empty">{{ loading ? '正在载入统计…' : '暂无过滤结果' }}</div>
    </section>
  </div>

  <div class="split-grid">
    <section class="panel">
      <div class="panel-heading"><div><h2>电力通信安全拓扑</h2><p>调度主站至站内设备的模拟通信路径</p></div></div>
      <NetworkTopology />
    </section>
    <section class="panel">
      <div class="panel-heading"><div><h2>异常类型分布</h2><p>按记录分类统计 · 条</p></div></div>
      <ChartView v-if="category.length" :option="categoryOptions" class="distribution-chart" label="异常类型分布" />
      <div v-else class="chart-empty short">{{ loading ? '正在载入统计…' : '暂无异常记录' }}</div>
    </section>
  </div>

  <section class="panel table-panel">
    <div class="panel-heading">
      <div><h2>近期通信记录</h2><p>最近写入的报文过滤结果</p></div>
      <a class="link-action" href="#logs">查看全部 <ArrowRight :size="15" /></a>
    </div>
    <LogsTable :rows="(summary?.recent ?? []).slice(0, 6)" :busy="loading" compact />
  </section>
</template>
