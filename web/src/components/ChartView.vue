<script setup>
import { onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { init, use } from 'echarts/core';
import { BarChart, LineChart, PieChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

use([BarChart, LineChart, PieChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer]);

const props = defineProps({ option: { type: Object, required: true }, label: { type: String, required: true } });
const host = ref(null);
let chart;
let observer;
function render() {
  chart?.setOption({
    animation: false,
    textStyle: { fontFamily: '"Segoe UI", "Microsoft YaHei", sans-serif', color: '#53637a' },
    ...props.option,
    tooltip: { renderMode: 'richText', ...props.option.tooltip },
  }, { notMerge: true });
}
onMounted(() => {
  chart = init(host.value);
  render();
  observer = new ResizeObserver(() => chart.resize());
  observer.observe(host.value);
});
watch(() => props.option, render);
onBeforeUnmount(() => {
  observer?.disconnect();
  chart?.dispose();
});
</script>

<template>
  <div ref="host" class="chart" role="img" :aria-label="label"></div>
</template>
