<script setup>
import { fields } from '../data.js';

defineProps({ modelValue: { type: Object, required: true }, required: Boolean });
const emit = defineEmits(['update:modelValue']);
function update(packet, field, value) {
  emit('update:modelValue', { ...packet, [field]: value });
}
</script>

<template>
  <div class="field-grid">
    <label v-for="field in fields" :key="field.key" class="field">
      <span>{{ field.label }}</span>
      <select
        v-if="field.key === 'protocol'"
        :name="field.key"
        :value="modelValue[field.key]"
        @change="update(modelValue, field.key, $event.target.value)"
      >
        <option value="TCP">TCP</option><option value="UDP">UDP</option>
      </select>
      <input
        v-else
        :name="field.key"
        :value="modelValue[field.key]"
        :placeholder="field.placeholder"
        :inputmode="field.numeric ? 'numeric' : 'text'"
        :required="required"
        autocomplete="off"
        spellcheck="false"
        class="mono"
        @input="update(modelValue, field.key, $event.target.value)"
      >
    </label>
  </div>
</template>
