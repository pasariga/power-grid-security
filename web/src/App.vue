<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue';
import {
  Activity, ChartNoAxesCombined, CircleHelp, ClipboardList, CloudUpload, Filter,
  LayoutDashboard, ShieldCheck, Zap,
} from 'lucide-vue-next';
import { request } from './data.js';
import Overview from './views/Overview.vue';
import Rules from './views/Rules.vue';
import Check from './views/Check.vue';
import Batch from './views/Batch.vue';
import Logs from './views/Logs.vue';
import Benchmark from './views/Benchmark.vue';

const navigation = [
  { id: 'overview', title: '安全态势总览', icon: LayoutDashboard, component: Overview },
  { id: 'rules', title: '白名单策略', icon: ShieldCheck, component: Rules },
  { id: 'check', title: '单条报文检测', icon: Filter, component: Check },
  { id: 'batch', title: '批量报文检测', icon: CloudUpload, component: Batch },
  { id: 'logs', title: '安全日志与告警', icon: ClipboardList, component: Logs },
  { id: 'benchmark', title: '算法性能分析', icon: ChartNoAxesCombined, component: Benchmark },
];
const route = ref(location.hash.slice(1));
const active = computed(() => navigation.find(({ id }) => id === route.value) ?? navigation[0]);
const connection = ref('checking');

function changeRoute() {
  route.value = location.hash.slice(1);
  window.scrollTo(0, 0);
}
async function checkConnection() {
  try {
    await request('/health');
    connection.value = 'up';
  } catch {
    connection.value = 'down';
  }
}
onMounted(() => {
  window.addEventListener('hashchange', changeRoute);
  checkConnection();
});
onUnmounted(() => window.removeEventListener('hashchange', changeRoute));
</script>

<template>
  <div class="workspace">
    <a class="skip-link" href="#main-content" @click.prevent="$refs.main.focus()">跳至工作区</a>
    <aside class="sidebar">
      <a class="brand" href="#overview" aria-label="电力通信安全平台首页">
        <span class="brand-icon"><Zap :size="23" :stroke-width="2.3" /></span>
        <span><strong>电力通信安全</strong><small>Power Grid Security</small></span>
      </a>
      <nav aria-label="平台功能">
        <p class="nav-caption">监控与策略</p>
        <a
          v-for="item in navigation"
          :key="item.id"
          :href="'#' + item.id"
          :class="{ active: item.id === active.id }"
          :aria-current="item.id === active.id ? 'page' : undefined"
        >
          <component :is="item.icon" :size="18" :stroke-width="1.75" />
          <span>{{ item.title }}</span>
        </a>
      </nav>
      <div class="sidebar-note">
        <CircleHelp :size="17" />
        <div><strong>本机模拟环境</strong><small>用户态模拟报文</small></div>
      </div>
    </aside>
    <div class="workarea">
      <header class="topbar">
        <div class="breadcrumb" aria-label="当前位置">
          <span>电力通信安全</span><span class="crumb-slash">/</span><strong>{{ active.title }}</strong>
        </div>
        <button
          class="system-status"
          :class="connection"
          :aria-label="'检查本地服务，当前' + connection"
          @click="checkConnection"
        >
          <Activity :size="16" />
          {{ connection === 'up' ? '本地服务在线' : connection === 'down' ? '本地服务离线' : '正在连接' }}
        </button>
      </header>
      <main id="main-content" ref="main" class="content" tabindex="-1">
        <component :is="active.component" :key="active.id" />
      </main>
    </div>
  </div>
</template>
