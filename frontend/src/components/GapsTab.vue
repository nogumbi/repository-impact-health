<script setup lang="ts">
// Heat map of languages against resource types. One hue, light to dark, with
// the count printed in every cell, so the grid doubles as the table view.
import { computed, onMounted, ref } from "vue";
import { api, type Coverage } from "../api";
import BarList from "./BarList.vue";

const data = ref<Coverage | null>(null);
const error = ref("");
const tip = ref<{ text: string; x: number; y: number } | null>(null);

onMounted(async () => {
  try {
    data.value = await api.coverage();
  } catch (e) {
    error.value = String(e);
  }
});

const types = computed(() => (data.value?.types ?? []).filter((t) => t.total > 0));
const max = computed(() =>
  Math.max(1, ...Object.values(data.value?.matrix ?? {}).flatMap((row) => Object.values(row))),
);

function step(count: number): number {
  if (count === 0) return 0;
  // Square-root scale so small counts are still distinguishable; steps 1 to 7.
  return Math.min(7, 1 + Math.floor(6 * Math.sqrt(count / max.value)));
}

function show(event: MouseEvent | FocusEvent, language: string, type: string, count: number) {
  const target = event.currentTarget as HTMLElement;
  const box = target.getBoundingClientRect();
  tip.value = { text: `${language}: ${count} ${type.toLowerCase()} resource${count === 1 ? "" : "s"}`, x: box.left, y: box.bottom + 6 };
}

const totals = computed(() =>
  [...(data.value?.languages ?? [])].sort((a, b) => b.total - a.total).map((l) => ({ name: l.name, value: l.total })),
);
</script>

<template>
  <p v-if="error" class="notice">{{ error }}</p>
  <template v-else-if="data">
    <section class="card">
      <h2>Resources per language and type</h2>
      <p class="sub">
        Darker means more resources. A multilingual resource counts once for each of its languages.
        {{ data.no_official_language }} records list no official South African language.
      </p>
      <div class="table-wrap">
        <table class="heat" @mouseleave="tip = null">
          <thead>
            <tr>
              <th>Language</th>
              <th v-for="t in types" :key="t.name" class="num">{{ t.label }}</th>
              <th class="num">All</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in data.languages" :key="l.code">
              <th scope="row">{{ l.name }}</th>
              <td
                v-for="t in types"
                :key="t.name"
                class="cell"
                :class="`s${step(data.matrix[l.code][t.name])}`"
                tabindex="0"
                @mouseenter="show($event, l.name, t.label, data.matrix[l.code][t.name])"
                @focus="show($event, l.name, t.label, data.matrix[l.code][t.name])"
                @blur="tip = null"
              >
                {{ data.matrix[l.code][t.name] }}
              </td>
              <td class="num total">{{ l.total }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="legend small muted" aria-hidden="true">
        <span>Fewer</span>
        <i v-for="n in 8" :key="n" :class="`s${n - 1}`" />
        <span>More</span>
      </div>
    </section>

    <section class="card">
      <h2>Biggest gaps</h2>
      <p class="sub">Where a language has the fewest resources of a type compared with the best covered language.</p>
      <ol class="gaps">
        <li v-for="g in data.gaps" :key="g.language + g.resource_type">
          <strong>{{ g.language }}</strong> has {{ g.count }} {{ g.resource_type.toLowerCase() }}
          resource{{ g.count === 1 ? "" : "s" }}, against {{ g.best_count }} for {{ g.best_language }}
          <span class="muted">({{ g.shortfall }} fewer)</span>.
        </li>
      </ol>
    </section>

    <section class="card">
      <h2>Resources per language</h2>
      <BarList :items="totals" />
    </section>

    <div v-if="tip" class="tooltip" :style="{ left: `${tip.x}px`, top: `${tip.y}px` }">{{ tip.text }}</div>
  </template>
  <p v-else class="muted" style="margin-top: 18px">Loading...</p>
</template>

<style scoped>
.heat { border-collapse: separate; border-spacing: 2px; }
.heat th, .heat td { border: 0; }
.heat th[scope="row"] { white-space: nowrap; color: var(--text-primary); font-size: 0.88rem; }
.cell { text-align: center; min-width: 76px; border-radius: 4px; font-variant-numeric: tabular-nums; font-weight: 600; }
.total { font-weight: 650; }
.s0 { background: var(--seq-0); color: var(--text-secondary); }
.s1 { background: var(--seq-1); color: #0e3d7e; }
.s2 { background: var(--seq-2); color: #0e3d7e; }
.s3 { background: var(--seq-3); color: #0e2a55; }
.s4 { background: var(--seq-4); color: #ffffff; }
.s5 { background: var(--seq-5); color: #ffffff; }
.s6 { background: var(--seq-6); color: #ffffff; }
.s7 { background: var(--seq-7); color: #ffffff; }
@media (prefers-color-scheme: dark) {
  .s1, .s2, .s3 { color: #efefef; }
  .s4, .s5 { color: #ffffff; }
  .s6, .s7 { color: #0b1b33; }
}
.legend { display: flex; align-items: center; gap: 3px; margin-top: 10px; }
.legend i { width: 22px; height: 12px; border-radius: 3px; display: inline-block; }
.legend span { margin: 0 6px; }
.gaps { margin: 0; padding-left: 22px; display: grid; gap: 6px; }
</style>
