<script setup lang="ts">
// A single-series horizontal bar chart with direct value labels and a
// per-bar tooltip (title attribute plus visible label, so never colour alone).
import { computed } from "vue";

const props = defineProps<{
  items: { name: string; value: number; label?: string; hint?: string }[];
  max?: number;
}>();

const top = computed(() => props.max ?? Math.max(1, ...props.items.map((i) => i.value)));
</script>

<template>
  <div class="bars" role="list">
    <div v-for="item in items" :key="item.name" class="bar-row" role="listitem" :title="item.hint ?? `${item.name}: ${item.label ?? item.value}`">
      <span class="name">{{ item.name }}</span>
      <span class="bar-track" aria-hidden="true">
        <span class="bar-fill" :style="{ width: `${(100 * item.value) / top}%`, display: 'block' }" />
      </span>
      <span class="val">{{ item.label ?? item.value }}</span>
    </div>
  </div>
</template>
