<script setup>
import { computed, nextTick, onMounted, reactive, ref } from 'vue';
import { Download, Pencil, Plus, Search, Trash2, Upload, X } from 'lucide-vue-next';
import FlowFields from '../components/FlowFields.vue';
import PageNav from '../components/PageNav.vue';
import { emptyTuple, integer, request, usePagination } from '../data.js';

const filters = reactive({ q: '', protocol: '', enabled: '' });
const applied = ref({ ...filters });
const { data, busy, error, load } = usePagination('/rules');
const selection = ref(null);
const form = ref({});
const mode = ref('');
const dialog = ref(null);
const saving = ref(false);
const actionError = ref('');
const notice = ref('');
const importInput = ref(null);
const defaultRule = { ...emptyTuple, name: '', scene: '', enabled: true };
const dialogTitle = computed(() => ({
  create: '添加策略', edit: '编辑策略', delete: '删除策略',
})[mode.value] ?? '');

function payload(rule) {
  const { id, ...fields } = rule;
  return fields;
}
function search() {
  applied.value = { ...filters };
  return load(applied.value);
}
function reset() {
  Object.assign(filters, { q: '', protocol: '', enabled: '' });
  search();
}
async function openDialog(nextMode, row = null) {
  actionError.value = '';
  selection.value = row;
  mode.value = nextMode;
  form.value = row ? payload(row) : { ...defaultRule };
  await nextTick();
  dialog.value.showModal();
}
function closeDialog() {
  dialog.value.close();
  selection.value = null;
  mode.value = '';
  actionError.value = '';
}
async function submit() {
  const id = selection.value?.id;
  saving.value = true;
  actionError.value = '';
  notice.value = '';
  try {
    if (mode.value === 'delete') await request('/rules/' + id, { method: 'DELETE' });
    else if (id != null) await request('/rules/' + id, { method: 'PUT', data: form.value });
    else await request('/rules', { method: 'POST', data: form.value });
    notice.value = mode.value === 'delete' ? '策略已删除' : '策略已保存';
    closeDialog();
    await load(applied.value, data.page);
  } catch (exception) {
    actionError.value = exception.message;
  } finally {
    saving.value = false;
  }
}
async function toggle(row) {
  saving.value = true;
  notice.value = '';
  actionError.value = '';
  try {
    await request('/rules/' + row.id, { method: 'PUT', data: { ...payload(row), enabled: !row.enabled } });
    notice.value = row.enabled ? '策略已停用' : '策略已启用';
    await load(applied.value, data.page);
  } catch (exception) {
    actionError.value = exception.message;
  } finally {
    saving.value = false;
  }
}
async function readCsv(event) {
  const file = event.target.files?.[0];
  if (!file) return;
  event.target.value = '';
  const upload = new FormData();
  upload.append('file', file);
  saving.value = true;
  notice.value = '';
  actionError.value = '';
  try {
    const result = await request('/rules/import', { method: 'POST', data: upload });
    notice.value = `已导入 ${integer(result.imported)} 条策略，当前策略版本 ${result.version}`;
    await load(applied.value);
  } catch (exception) {
    actionError.value = exception.message;
  } finally {
    saving.value = false;
  }
}
onMounted(search);
</script>

<template>
  <div class="page-heading">
    <div><h1>白名单策略</h1><p>管理允许转发的精确五元组。停用的策略不参与匹配。</p></div>
    <div class="actions">
      <a class="btn" href="/api/rules/export" download><Download :size="16" /> 导出策略</a>
      <button class="btn" type="button" :disabled="saving" @click="importInput.click()"><Upload :size="16" /> 导入策略</button>
      <button class="btn primary" type="button" :disabled="saving" @click="openDialog('create')"><Plus :size="17" /> 添加策略</button>
    </div>
  </div>
  <input ref="importInput" type="file" class="sr-only" aria-label="策略 CSV 文件" tabindex="-1" accept=".csv,text/csv" @change="readCsv">
  <p v-if="notice" class="notice success" role="status">{{ notice }}</p>
  <p v-if="error || (!mode && actionError)" class="notice error" role="alert">{{ error || actionError }}</p>

  <section class="panel table-panel">
    <div class="panel-heading">
      <div><h2>策略列表</h2><p>同一五元组在策略表中唯一</p></div>
      <a class="link-action" href="/api/sample/rules" download>下载策略样例 <Download :size="13" /></a>
    </div>
    <form class="filter-bar" @submit.prevent="search">
      <label class="field search-field"><span>搜索</span><span class="input-icon"><Search :size="15" /><input v-model="filters.q" placeholder="名称、场景或 IP 地址"></span></label>
      <label class="field"><span>传输层协议</span><select v-model="filters.protocol"><option value="">全部协议</option><option>TCP</option><option>UDP</option></select></label>
      <label class="field"><span>策略状态</span><select v-model="filters.enabled"><option value="">全部状态</option><option value="true">已启用</option><option value="false">已停用</option></select></label>
      <button class="btn primary" type="submit" :disabled="busy">查询</button>
      <button class="btn" type="button" @click="reset">重置</button>
    </form>
    <div class="table-wrap">
      <table :aria-busy="busy">
        <thead><tr>
          <th scope="col">编号</th><th scope="col">策略名称</th><th scope="col">源 IP</th><th scope="col">目的 IP</th>
          <th scope="col">源端口</th><th scope="col">目的端口</th><th scope="col">协议</th><th scope="col">状态</th>
          <th scope="col">操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="row in data.items" :key="row.id">
            <td class="mono text-muted">{{ row.id }}</td>
            <td><strong class="cell-title">{{ row.name }}</strong><small class="cell-caption">{{ row.scene || '—' }}</small></td>
            <td class="mono">{{ row.src_ip }}</td><td class="mono">{{ row.dst_ip }}</td>
            <td class="mono">{{ row.src_port }}</td><td class="mono">{{ row.dst_port }}</td>
            <td><span class="protocol">{{ row.protocol }}</span></td>
            <td><span class="tag" :class="row.enabled ? 'positive' : 'neutral'">{{ row.enabled ? '已启用' : '已停用' }}</span></td>
            <td class="table-actions">
              <button class="mini-action" type="button" :aria-label="'编辑策略 ' + row.name" title="编辑" @click="openDialog('edit', row)"><Pencil :size="14" /></button>
              <button class="mini-action text-action" type="button" :aria-label="(row.enabled ? '停用策略 ' : '启用策略 ') + row.name" :disabled="saving" @click="toggle(row)">{{ row.enabled ? '停用' : '启用' }}</button>
              <button class="mini-action danger" type="button" :aria-label="'删除策略 ' + row.name" title="删除" @click="openDialog('delete', row)"><Trash2 :size="14" /></button>
            </td>
          </tr>
          <tr v-if="!data.items.length"><td colspan="9" class="empty-cell">{{ busy ? '正在载入…' : '暂无符合条件的策略' }}</td></tr>
        </tbody>
      </table>
    </div>
    <PageNav :data="data" @change="load(applied, $event)" />
  </section>

  <dialog ref="dialog" class="modal" aria-labelledby="rule-dialog-title" @cancel.prevent="!saving && closeDialog()">
    <form v-if="mode" @submit.prevent="submit">
      <div class="modal-heading">
        <h2 id="rule-dialog-title">{{ dialogTitle }}</h2>
        <button class="btn btn-icon" type="button" aria-label="关闭策略对话框" :disabled="saving" @click="closeDialog"><X :size="19" /></button>
      </div>
      <div class="modal-body">
        <p v-if="actionError" class="notice error" role="alert">{{ actionError }}</p>
        <p v-if="mode === 'delete'">删除「{{ selection.name }}」后，当前五元组将不再命中该策略。</p>
        <template v-else>
          <div class="field-grid">
            <label class="field"><span>策略名称</span><input v-model="form.name" name="name" maxlength="100" required autofocus></label>
            <label class="field"><span>通信场景</span><input v-model="form.scene" name="scene" maxlength="100"></label>
          </div>
          <FlowFields v-model="form" required />
          <label class="check-field"><input v-model="form.enabled" type="checkbox"> 启用策略</label>
        </template>
      </div>
      <div class="modal-actions">
        <button class="btn" type="button" :disabled="saving" @click="closeDialog">取消</button>
        <button class="btn" :class="mode === 'delete' ? 'danger-button' : 'primary'" type="submit" :disabled="saving">{{ mode === 'delete' ? '确认删除' : '保存策略' }}</button>
      </div>
    </form>
  </dialog>
</template>
