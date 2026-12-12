<script setup>
import { computed } from 'vue';
import { ChevronLeft, ChevronRight } from 'lucide-vue-next';
import { integer } from '../data.js';

const props = defineProps({ data: { type: Object, required: true } });
defineEmits(['change']);
const pages = computed(() => Math.max(1, Math.ceil(props.data.total / props.data.page_size)));
const start = computed(() => props.data.total ? (props.data.page - 1) * props.data.page_size + 1 : 0);
</script>

<template>
  <div class="pagination">
    <span>显示 {{ integer(start) }}–{{ integer(Math.min(data.page * data.page_size, data.total)) }} · 共 {{ integer(data.total) }} 条</span>
    <div class="page-controls">
      <button class="btn btn-icon" type="button" aria-label="上一页" :disabled="data.page <= 1" @click="$emit('change', data.page - 1)">
        <ChevronLeft :size="17" />
      </button>
      <span class="numeric">{{ data.page }} / {{ pages }}</span>
      <button class="btn btn-icon" type="button" aria-label="下一页" :disabled="data.page >= pages" @click="$emit('change', data.page + 1)">
        <ChevronRight :size="17" />
      </button>
    </div>
  </div>
</template>
