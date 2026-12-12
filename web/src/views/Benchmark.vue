<script setup>
import { computed, onMounted, ref } from 'vue';
import { Activity, Download, RefreshCw } from 'lucide-vue-next';
import ChartView from '../components/ChartView.vue';
import { algorithms, integer, number, percent, request, scenarios, time } from '../data.js';

const suites = { rules: '规则规模', volume: '报文规模', access: '命中分布', distribution: '索引分布' };
const colors = ['#4d6fa8', '#16896b', '#aa671d'];
const suite = ref('rules');
const result = ref(null);
const error = ref('');
const loading = ref(false);
const details = ref(false);
const rows = computed(() => (result.value?.rows ?? []).filter((row) => row.suite === suite.value
  || (suite.value === 'volume' && row.suite === 'rules' && row.rules === 1000)));
const groups = computed(() => {
  const map = new Map();
  for (const row of rows.value) {
    const group = [row.scenario, row.rules, row.packets, row.hit_rate].join('/');
    if (!map.has(group)) map.set(group, { ...row, values: {} });
    map.get(group).values[row.algorithm] = row;
  }
  const values = [...map.values()];
  if (suite.value === 'rules') values.sort((a, b) => a.rules - b.rules);
  if (suite.value === 'volume') values.sort((a, b) => a.packets - b.packets);
  return values;
});
const graphLabels = computed(() => {
  if (suite.value === 'rules') return groups.value.map((row) => integer(row.rules));
  if (suite.value === 'volume') return groups.value.map((row) => integer(row.packets));
  const simple = groups.value.map((row) => scenarios[row.scenario] ?? row.scenario);
  return groups.value.map((row, index) => simple.filter((label) => label === simple[index]).length > 1
    ? simple[index] + '\n' + percent(row.hit_rate, 0) + ' / ' + integer(row.rules)
    : simple[index]);
});
const axisName = computed(() => ({ rules: '规则数', volume: '报文数', access: '访问场景', distribution: '索引分布' })[suite.value]);
const floorMetric = (metric) => {
  const values = rows.value.map((row) => row[metric]).filter((value) => value != null);
  return values.length ? Math.min(...values) : null;
};
function fmtAxis(value) {
  if (value >= 1e6) return number(value / 1e6, 1) + 'M';
  if (value >= 1e3) return number(value / 1e3, 1) + 'k';
  return value;
}
function chartConfig(metric) {
  const log = rows.value.length > 0 && rows.value.every((row) => row[metric] > 0)
    && Math.max(...rows.value.map((row) => row[metric])) / Math.min(...rows.value.map((row) => row[metric])) >= 100;
  const type = ['rules', 'volume'].includes(suite.value) ? 'line' : 'bar';
  return {
    color: colors,
    grid: { left: 12, right: 22, top: 15, bottom: 44, containLabel: true },
    legend: { bottom: 0, itemWidth: 13, itemHeight: 8, textStyle: { color: '#53637a' } },
    tooltip: { trigger: 'axis', valueFormatter: (value) => number(value, metric === 'pps' ? 0 : 3) },
    xAxis: {
      type: 'category', data: graphLabels.value, name: axisName.value, nameLocation: 'center', nameGap: 28,
      axisLine: { lineStyle: { color: '#dce4ef' } }, axisLabel: { color: '#53637a', interval: 0 },
    },
    yAxis: {
      type: log ? 'log' : 'value', min: log ? undefined : 0,
      axisLabel: { color: '#53637a', formatter: fmtAxis }, splitLine: { lineStyle: { color: '#e9eef5' } },
    },
    series: Object.entries(algorithms).map(([id, name]) => ({
      name, type, data: groups.value.map((group) => group.values[id]?.[metric] ?? null),
      symbolSize: 6, lineStyle: { width: 2 }, barMaxWidth: 18, itemStyle: type === 'bar' ? { borderRadius: [3, 3, 0, 0] } : undefined,
    })),
  };
}
const throughput = computed(() => chartConfig('pps'));
const p95 = computed(() => chartConfig('p95_us'));
function scaleLabel(config, unit) {
  return unit + (config.yAxis.type === 'log' ? ' · 对数刻度' : '');
}
async function load() {
  loading.value = true;
  error.value = '';
  try {
    result.value = await request('/benchmark');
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
    <div><h1>算法性能分析</h1><p>对比同一测试输入上的三种五元组匹配算法。</p></div>
    <div class="actions">
      <button class="btn" type="button" :disabled="loading" @click="load"><RefreshCw :size="15" /> 刷新实测数据</button>
      <a v-if="result?.rows.length" class="btn primary" href="/api/benchmark/export" download><Download :size="16" /> 导出测试数据</a>
    </div>
  </div>
  <p v-if="error" class="notice error" role="alert">{{ error }}</p>
  <section v-if="!result?.rows.length" class="panel empty-state">
    <span class="empty-icon"><Activity :size="26" :stroke-width="1.55" /></span>
    <strong>{{ loading ? '正在读取性能数据' : '暂无性能数据' }}</strong>
    <p>{{ loading ? '读取完成后将显示对比图表。' : '运行项目的性能测试脚本后，刷新实测数据。' }}</p>
  </section>
  <template v-else>
    <div class="benchmark-tools">
      <div class="segments" aria-label="实验维度">
        <button v-for="(label, key) in suites" :key="key" type="button" :aria-pressed="suite === key" @click="suite = key">{{ label }}</button>
      </div>
      <div v-if="result.environment" class="run-meta">
        <span>测试时间 {{ time(result.environment.measured_at) }}</span>
        <span>种子 <strong>{{ result.environment.seed }}</strong></span>
        <span>重复 <strong>{{ result.environment.repeats }}</strong> 次</span>
      </div>
    </div>
    <div class="split-grid equal">
      <section class="panel">
        <div class="panel-heading"><div><h2>匹配吞吐量</h2><p>{{ scaleLabel(throughput, '报文 / 秒') }}</p></div></div>
        <ChartView v-if="rows.length" :option="throughput" class="benchmark-chart" label="三种算法吞吐量对比" />
        <div v-else class="chart-empty">当前实验维度暂无样本</div>
      </section>
      <section class="panel">
        <div class="panel-heading"><div><h2>P95 匹配延迟</h2><p>{{ scaleLabel(p95, 'µs / 报文') }}</p></div></div>
        <ChartView v-if="rows.length" :option="p95" class="benchmark-chart" label="三种算法 P95 延迟对比" />
        <div v-else class="chart-empty">当前实验维度暂无样本</div>
      </section>
    </div>
    <section class="panel table-panel">
      <div class="panel-heading">
        <div>
          <h2>{{ suites[suite] }}实测结果</h2>
          <p>最低正确率 {{ percent(floorMetric('accuracy'), 2) }} · 最低算法一致性 {{ percent(floorMetric('agreement'), 2) }}</p>
        </div>
        <label class="check-field"><input v-model="details" type="checkbox"> 显示构建、更新与内存指标</label>
      </div>
      <div class="table-wrap">
        <table class="bench-table">
          <thead><tr>
            <th scope="col">算法</th><th scope="col">场景</th><th scope="col">规则数</th><th scope="col">报文数</th>
            <th scope="col">命中率</th><th scope="col">总耗时 ms</th><th scope="col">均值 µs</th><th scope="col">P95 µs</th>
            <th scope="col">吞吐量 条/s</th><th scope="col">正确率</th><th scope="col">一致性</th>
            <template v-if="details"><th scope="col">构建 ms</th><th scope="col">更新 ms</th><th scope="col">额外内存 B</th></template>
          </tr></thead>
          <tbody>
            <template v-for="group in groups" :key="[group.scenario, group.rules, group.packets, group.hit_rate].join('/')">
              <tr v-for="(row, id) in group.values" :key="id">
                <td>{{ algorithms[id] ?? id }}</td><td>{{ scenarios[row.scenario] ?? row.scenario }}</td>
                <td class="mono">{{ integer(row.rules) }}</td><td class="mono">{{ integer(row.packets) }}</td>
                <td class="mono">{{ percent(row.hit_rate) }}</td><td class="mono">{{ number(row.total_ms) }}</td>
                <td class="mono">{{ number(row.mean_us, 3) }}</td><td class="mono">{{ number(row.p95_us, 3) }}</td>
                <td class="mono">{{ integer(Math.round(row.pps)) }}</td><td class="mono">{{ percent(row.accuracy, 2) }}</td>
                <td class="mono">{{ percent(row.agreement, 2) }}</td>
                <template v-if="details"><td class="mono">{{ number(row.build_ms, 3) }}</td><td class="mono">{{ number(row.update_ms, 3) }}</td><td class="mono">{{ integer(row.memory_bytes) }}</td></template>
              </tr>
            </template>
            <tr v-if="!rows.length"><td :colspan="details ? 14 : 11" class="empty-cell">当前实验维度暂无测试记录</td></tr>
          </tbody>
        </table>
      </div>
      <div v-if="result.environment" class="table-note environment">
        <span>{{ result.environment.os }}</span><span>{{ result.environment.cpu }}</span><span>Python {{ result.environment.python }}</span>
      </div>
    </section>
  </template>
</template>
