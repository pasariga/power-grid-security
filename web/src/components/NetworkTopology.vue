<script setup>
import { ArrowRight, Building2, Cpu, Gauge, Server, ShieldCheck, SlidersHorizontal } from 'lucide-vue-next';

const vertices = [
  { title: '调度主站', detail: '远程调度与遥测', icon: Server },
  { title: '纵向安全装置', detail: '五元组白名单', icon: ShieldCheck, central: true },
  { title: '变电站', detail: '站内监控网络', icon: Building2 },
];
const devices = [
  { name: '远动终端 RTU', icon: Gauge },
  { name: '监控设备 IED', icon: Cpu },
  { name: '站内采集 PLC', icon: SlidersHorizontal },
];
</script>

<template>
  <figure class="network" aria-label="模拟调度主站经纵向安全装置连接变电站与站内设备">
    <div class="net-main">
      <template v-for="(vertex, index) in vertices" :key="vertex.title">
        <div v-if="index" class="net-edge" aria-hidden="true"><span></span><ArrowRight :size="15" /></div>
        <div class="net-device" :class="{ central: vertex.central }">
          <span class="net-icon"><component :is="vertex.icon" :size="20" /></span>
          <div><strong>{{ vertex.title }}</strong><small>{{ vertex.detail }}</small></div>
        </div>
      </template>
    </div>
    <div class="net-devices">
      <span v-for="device in devices" :key="device.name">
        <component :is="device.icon" :size="14" /> {{ device.name }}
      </span>
    </div>
    <figcaption>模拟通信关系 · 站内设备经变电站端接入</figcaption>
  </figure>
</template>
