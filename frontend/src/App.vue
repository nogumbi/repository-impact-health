<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type Status } from "./api";
import ReuseTab from "./components/ReuseTab.vue";
import HealthTab from "./components/HealthTab.vue";
import GapsTab from "./components/GapsTab.vue";

const tabs = [
  { id: "reuse", label: "Reuse evidence" },
  { id: "health", label: "Metadata health" },
  { id: "gaps", label: "Language gaps" },
] as const;
type TabId = (typeof tabs)[number]["id"];

const initial = (location.hash.slice(1) as TabId) || "reuse";
const active = ref<TabId>(tabs.some((t) => t.id === initial) ? initial : "reuse");
const status = ref<Status | null>(null);
const error = ref("");

function select(id: TabId) {
  active.value = id;
  history.replaceState(null, "", `#${id}`);
}

function onKey(event: KeyboardEvent, index: number) {
  const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
  if (!step) return;
  const next = tabs[(index + step + tabs.length) % tabs.length];
  select(next.id);
  document.getElementById(`tab-${next.id}`)?.focus();
}

const harvested = computed(() =>
  status.value?.harvested_at ? new Date(status.value.harvested_at).toLocaleDateString("en-ZA", { dateStyle: "long" }) : "",
);

onMounted(async () => {
  try {
    status.value = await api.status();
  } catch (e) {
    error.value = String(e);
  }
});
</script>

<template>
  <div class="page">
    <header>
      <h1>Repository Impact and Health</h1>
      <p class="muted" style="margin: 6px 0 0">
        Evidence of reuse, metadata quality and language coverage for the SADiLaR language resource repository.
      </p>
      <p v-if="status" class="small muted" style="margin: 6px 0 0">
        {{ status.records }} records
        <template v-if="status.records_source === 'live'">harvested from the live repository on {{ harvested }}</template>
        <strong v-else-if="status.records_source === 'sample'">from the saved 50 record sample (the live repository was not used)</strong>
      </p>
      <p v-if="error" class="notice">Could not load data: {{ error }}</p>
    </header>

    <nav class="tabs" role="tablist" aria-label="Dashboard sections">
      <button
        v-for="(tab, i) in tabs"
        :id="`tab-${tab.id}`"
        :key="tab.id"
        role="tab"
        :aria-selected="active === tab.id"
        :aria-controls="`panel-${tab.id}`"
        :tabindex="active === tab.id ? 0 : -1"
        :class="{ active: active === tab.id }"
        @click="select(tab.id)"
        @keydown="onKey($event, i)"
      >
        {{ tab.label }}
      </button>
    </nav>

    <main :id="`panel-${active}`" role="tabpanel" :aria-labelledby="`tab-${active}`">
      <ReuseTab v-if="active === 'reuse'" />
      <HealthTab v-else-if="active === 'health'" />
      <GapsTab v-else />
    </main>

    <footer>
      Independent portfolio project by Nobantu Gumbi. Uses public data only. Not affiliated with the South African
      Centre for Digital Language Resources.
    </footer>
  </div>
</template>

<style scoped>
header h1 { font-size: 1.7rem; letter-spacing: -0.01em; }
.tabs { display: flex; gap: 4px; margin-top: 22px; border-bottom: 1px solid var(--border); overflow-x: auto; }
.tabs button {
  border: 0; border-bottom: 3px solid transparent; border-radius: 0; background: none;
  padding: 10px 14px; color: var(--text-secondary); font-weight: 600; white-space: nowrap;
}
.tabs button.active { color: var(--text-primary); border-bottom-color: var(--accent); }
footer { margin-top: 36px; padding-top: 16px; border-top: 1px solid var(--border); color: var(--text-secondary); font-size: 0.85rem; }
</style>
