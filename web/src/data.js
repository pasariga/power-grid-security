import { reactive, ref } from 'vue';

export const algorithms = {
  sequential: '顺序匹配',
  hash: '哈希匹配',
  hierarchical: '多级索引',
};
export const scenarios = {
  mixed: '混合流量',
  front: '前部命中',
  tail: '尾部命中',
  miss: '全部未命中',
  uniform: '均匀分布',
  concentrated: '集中分布',
};
export const anomalies = {
  normal: '正常',
  unauthorized_source: '未授权源地址',
  unauthorized_destination: '未授权目的地址',
  invalid_port: '非法端口',
  protocol_mismatch: '协议不匹配',
  high_frequency: '高频访问',
  malformed: '格式错误',
  unclassified: '未命中策略',
};
export const alertKinds = {
  burst_allowed: '已授权流量突发',
  burst_denied: '被拒绝流量突发',
};
export const batchStates = {
  queued: '等待处理',
  running: '正在处理',
  complete: '处理完成',
  failed: '处理失败',
};
export const fields = [
  { key: 'src_ip', label: '源 IP 地址', placeholder: '如 10.1.0.10' },
  { key: 'dst_ip', label: '目的 IP 地址', placeholder: '如 10.2.0.20' },
  { key: 'src_port', label: '源端口', placeholder: '1–65535', numeric: true },
  { key: 'dst_port', label: '目的端口', placeholder: '1–65535', numeric: true },
  { key: 'protocol', label: '传输层协议' },
];
export const emptyTuple = {
  src_ip: '', dst_ip: '', src_port: '', dst_port: '', protocol: 'TCP',
};
const formatter = new Intl.NumberFormat('zh-CN');
const timestamps = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit',
  minute: '2-digit', second: '2-digit', hour12: false,
});
export const integer = (value) => value == null ? '—' : formatter.format(value);
export const number = (value, digits = 2) => value == null ? '—' : Number(value).toFixed(digits);
export const percent = (value, digits = 1) => value == null ? '—' : `${number(value * 100, digits)}%`;
export function time(value) {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : timestamps.format(date);
}
export function endpoint(ip, port) {
  if (!ip) return '—';
  if (!port) return String(ip);
  return ip.includes(':') ? `[${ip}]:${port}` : `${ip}:${port}`;
}
export function errorMessage(detail) {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    return detail.map(({ loc, msg }) => {
      const field = fields.find(({ key }) => key === loc?.at(-1));
      return `${field?.label ?? loc?.at(-1) ?? '输入'} ${msg ?? '校验失败'}`;
    }).join('；');
  }
  return '请求失败，请重试';
}
export async function request(path, { method = 'GET', data, query } = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== '' && value != null) params.set(key, value);
  }
  const multipart = data instanceof FormData;
  let response;
  try {
    response = await fetch(`/api${path}${params.size ? '?' + params : ''}`, {
      method,
      headers: data == null || multipart ? undefined : { 'Content-Type': 'application/json' },
      body: data == null || multipart ? data : JSON.stringify(data),
    });
  } catch {
    throw new Error('本地服务连接失败，请检查启动状态。');
  }
  if (response.status === 204) return undefined;
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorMessage(body?.detail));
  return body;
}

export function usePagination(path) {
  const data = reactive({ items: [], page: 1, page_size: 15, total: 0 });
  const busy = ref(false);
  const error = ref('');
  let sequence = 0;

  async function load(filters, page = 1) {
    const current = ++sequence;
    busy.value = true;
    error.value = '';
    try {
      const response = await request(typeof path === 'function' ? path() : path, {
        query: { ...filters, page, page_size: data.page_size },
      });
      if (current !== sequence) return;
      if (!response.items.length && page > 1 && response.total) {
        await load(filters, Math.ceil(response.total / response.page_size));
        return;
      }
      Object.assign(data, response);
    } catch (exception) {
      if (current === sequence) error.value = exception.message;
    } finally {
      if (current === sequence) busy.value = false;
    }
  }
  return { data, busy, error, load };
}
