<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type MetadataHealth } from "../api";
import BarList from "./BarList.vue";

const data = ref<MetadataHealth | null>(null);
const error = ref("");
const showAll = ref(false);

onMounted(async () => {
  try {
    data.value = await api.metadataHealth();
  } catch (e) {
    error.value = String(e);
  }
});

const gapBars = computed(() =>
  (data.value?.failures ?? []).map((f) => ({
    name: `${f.label}${f.severity === "mandatory" ? "" : " (recommended)"}`,
    value: f.percent,
    label: `${f.percent}%`,
    hint: `${f.count} records (${f.percent}%) fail: ${f.label}. ${f.fix}`,
  })),
);
const bandBars = computed(() =>
  Object.entries(data.value?.score_bands ?? {}).map(([band, n]) => ({ name: `Score ${band}`, value: n })),
);
const worst = computed(() => (data.value?.records_list ?? []).slice(0, showAll.value ? undefined : 25));
</script>

<template>
  <p v-if="error" class="notice">{{ error }}</p>
  <template v-else-if="data">
    <div class="tiles">
      <div class="tile">
        <div class="value">{{ data.average_score }}</div>
        <div class="label">average metadata score out of 100</div>
      </div>
      <div class="tile">
        <div class="value">{{ data.mandatory_complete_percent }}%</div>
        <div class="label">
          of records have every mandatory field ({{ data.mandatory_complete }} of {{ data.records }})
        </div>
      </div>
      <div class="tile">
        <div class="value">{{ data.failures[0]?.percent ?? 0 }}%</div>
        <div class="label">missing the most common gap: {{ data.failures[0]?.label ?? "none" }}</div>
      </div>
    </div>

    <section class="card">
      <div class="heading-row">
        <div>
          <h2>Most common gaps</h2>
          <p class="sub">Share of records failing each rule. Rules come from <code>metadata_rules.toml</code>, based on the
            SADiLaR metadata procedures.</p>
        </div>
        <a class="button primary" :href="api.fixListUrl" download>Download CSV fix list</a>
      </div>
      <BarList :items="gapBars" :max="100" />
    </section>

    <section class="card">
      <h2>Score distribution</h2>
      <p class="sub">Records per score band.</p>
      <BarList :items="bandBars" />
    </section>

    <section class="card">
      <h2>Records that need the most attention</h2>
      <p class="sub">Lowest scores first. The CSV fix list has one row per problem, with advice for curators.</p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th>Record</th><th class="num">Score</th><th>Missing or invalid</th></tr>
          </thead>
          <tbody>
            <tr v-for="r in worst" :key="r.handle">
              <td><a :href="r.url" target="_blank" rel="noopener">{{ r.title }}</a></td>
              <td class="num">{{ r.score }}</td>
              <td>{{ r.missing.join(", ") || "Nothing" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <button v-if="data.records_list.length > 25" style="margin-top: 12px" @click="showAll = !showAll">
        {{ showAll ? "Show fewer" : `Show all ${data.records_list.length} records` }}
      </button>
    </section>
  </template>
  <p v-else class="muted" style="margin-top: 18px">Loading...</p>
</template>

<style scoped>
.heading-row { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; flex-wrap: wrap; }
</style>
