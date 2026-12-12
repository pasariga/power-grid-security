<script setup>
import { onMounted, ref } from 'vue';
import { ArrowRight, Ban, CircleCheck, Filter, RotateCcw, ScanLine } from 'lucide-vue-next';
import FlowFields from '../components/FlowFields.vue';
import { algorithms, alertKinds, anomalies, emptyTuple, endpoint, number, request } from '../data.js';

const packet = ref({ ...emptyTuple });
const algorithm = ref('hash');
const presets = ref([]);
const result = ref(null);
const submitted = ref(null);
const busy = ref(false);
const error = ref('');
const presetsError = ref('');
function fill(preset) {
  packet.value = { ...preset.packet };
}
function reset() {
  packet.value = { ...emptyTuple };
  result.value = null;
  submitted.value = null;
  error.value = '';
}
async function check() {
  const input = { ...packet.value };
  const selected = algorithm.value;
  busy.value = true;
  error.value = '';
  result.value = null;
  try {
    result.value = await request('/check', { method: 'POST', data: { algorithm: selected, packet: input } });
    submitted.value = input;
  } catch (exception) {
    error.value = exception.message;
  } finally {
    busy.value = false;
  }
}
onMounted(async () => {
  try {
    presets.value = await request('/presets');
  } catch (exception) {
    presetsError.value = exception.message;
  }
});
</script>

<template>
  <div class="page-heading">
    <div><h1>单条报文检测</h1><p>提交一个五元组，查看策略命中、处理耗时与过滤路径。</p></div>
  </div>
  <div class="check-grid">
    <section class="panel task-panel">
      <div class="panel-heading"><div><h2>报文输入</h2><p>所有字段均以所选算法进行精确匹配</p></div><Filter class="section-icon" :size="19" /></div>
      <form class="panel-body" @submit.prevent="check">
        <div v-if="presets.length" class="preset-list">
          <span>演示预设</span>
          <button v-for="preset in presets" :key="preset.label" class="btn small" type="button" :disabled="busy" @click="fill(preset)">{{ preset.label }}</button>
        </div>
        <p v-if="presetsError" class="notice error" role="alert">{{ presetsError }}</p>
        <FlowFields v-model="packet" />
        <label class="field">
          <span>匹配算法</span>
          <select v-model="algorithm" name="algorithm"><option v-for="(name, id) in algorithms" :key="id" :value="id">{{ name }}</option></select>
        </label>
        <div class="actions form-actions">
          <button class="btn primary" type="submit" :disabled="busy"><ScanLine :size="17" /> {{ busy ? '正在检测…' : '执行检测' }}</button>
          <button class="btn" type="button" :disabled="busy" @click="reset"><RotateCcw :size="15" /> 清空输入</button>
        </div>
      </form>
    </section>

    <section class="panel task-panel" aria-live="polite" aria-labelledby="check-result-heading" :aria-busy="busy">
      <div class="panel-heading"><div><h2 id="check-result-heading">检测结果</h2><p>过滤决策与策略匹配详情</p></div></div>
      <div v-if="error" class="panel-body"><p class="notice error" role="alert">{{ error }}</p></div>
      <div v-else-if="result" class="panel-body">
        <div class="decision" :class="result.result === 'allow' ? 'positive' : 'negative'">
          <component :is="result.result === 'allow' ? CircleCheck : Ban" :size="23" />
          <div><strong>{{ result.result === 'allow' ? '允许转发' : '拒绝转发' }}</strong><small>{{ result.reason }}</small></div>
        </div>
        <div class="tuple-line" aria-label="已提交报文的源和目的地址">
          <code>{{ endpoint(submitted.src_ip, submitted.src_port) }}</code><ArrowRight :size="16" /><code>{{ endpoint(submitted.dst_ip, submitted.dst_port) }}</code>
          <span class="protocol">{{ submitted.protocol }}</span>
        </div>
        <dl class="detail-grid">
          <div><dt>命中规则</dt><dd>{{ result.rule ? '#' + result.rule.id + ' ' + result.rule.name : '—' }}</dd></div>
          <div><dt>策略版本</dt><dd>{{ result.version }}</dd></div>
          <div><dt>处理耗时</dt><dd>{{ result.latency_ns == null ? '—' : number(result.latency_ns / 1000, 3) + ' µs' }}</dd></div>
          <div><dt>异常分类</dt><dd>{{ result.alert ? alertKinds[result.alert] ?? result.alert : anomalies[result.anomaly] ?? result.anomaly ?? '—' }}</dd></div>
        </dl>
        <div class="trace">
          <h3>匹配过程</h3>
          <ol><li v-for="(step, index) in result.trace" :key="index">{{ step }}</li></ol>
        </div>
      </div>
      <div v-else class="empty-state">
        <span class="empty-icon"><ScanLine :size="27" :stroke-width="1.4" /></span>
        <strong>{{ busy ? '正在匹配策略' : '等待检测' }}</strong>
        <p>{{ busy ? '正在读取本次报文的过滤结果。' : '填写五元组或使用演示预设后执行检测。' }}</p>
      </div>
    </section>
  </div>
</template>
