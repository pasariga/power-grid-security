<script setup>
import { alertKinds, anomalies, endpoint, number, time } from '../data.js';

defineProps({
  rows: { type: Array, required: true },
  busy: Boolean,
  compact: Boolean,
});
</script>

<template>
  <div class="table-wrap">
    <table :aria-busy="busy">
      <thead><tr>
        <th scope="col">时间</th><th v-if="!compact" scope="col">报文编号</th>
        <th scope="col">源端点</th><th scope="col">目的端点</th><th scope="col">协议</th>
        <th scope="col">过滤结果</th><th scope="col">分类</th><th v-if="!compact" scope="col">耗时</th>
      </tr></thead>
      <tbody>
        <tr v-for="row in rows" :key="row.id">
          <td class="mono">{{ time(row.timestamp) }}</td>
          <td v-if="!compact" class="mono">{{ row.packet_id ?? '—' }}</td>
          <td class="mono">{{ endpoint(row.src_ip, row.src_port) }}</td>
          <td class="mono">{{ endpoint(row.dst_ip, row.dst_port) }}</td>
          <td><span class="protocol">{{ row.protocol || '—' }}</span></td>
          <td><span class="tag" :class="row.result === 'allow' ? 'positive' : 'negative'">{{ row.result === 'allow' ? '允许' : '拒绝' }}</span></td>
          <td :title="row.reason">{{ row.alert ? alertKinds[row.alert] ?? row.alert : anomalies[row.anomaly] ?? row.anomaly ?? '—' }}</td>
          <td v-if="!compact" class="mono">{{ row.latency_ns == null ? '—' : number(row.latency_ns / 1000) + ' µs' }}</td>
        </tr>
        <tr v-if="!rows.length"><td class="empty-cell" :colspan="compact ? 6 : 8">{{ busy ? '正在载入…' : '暂无匹配记录' }}</td></tr>
      </tbody>
    </table>
  </div>
</template>
