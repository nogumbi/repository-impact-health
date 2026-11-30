<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { api, type ReuseDetail, type ReuseSummary } from "../api";
import BarList from "./BarList.vue";

const data = ref<ReuseSummary | null>(null);
const error = ref("");
const openHandle = ref<string | null>(null);
const detail = ref<ReuseDetail | null>(null);
const showMentions = ref(false);

onMounted(async () => {
  try {
    data.value = await api.reuse();
  } catch (e) {
    error.value = String(e);
  }
});

async function toggle(handle: string) {
  if (openHandle.value === handle) {
    openHandle.value = null;
    return;
  }
  openHandle.value = handle;
  detail.value = null;
  detail.value = await api.reuseFor(handle);
}

const incomplete = computed(() => data.value?.sources.filter((s) => !s.complete || s.running) ?? []);
const topBars = computed(() =>
  (data.value?.top ?? []).map((r) => ({
    name: r.title,
    value: r.works,
    label: `${r.works}`,
    hint: `${r.title}: ${r.works} works (${r.high_works} high, ${r.medium_works} medium confidence)`,
  })),
);
const unlinkedBars = computed(() =>
  (data.value?.unlinked.reasons ?? []).map((r) => ({ name: r.label, value: r.count })),
);
const matchLabel: Record<string, string> = { handle: "Handle", islrn: "ISLRN", doi: "DOI", title: "Exact title" };
</script>

<template>
  <p v-if="error" class="notice">{{ error }}</p>
  <template v-else-if="data">
    <section class="card findings" aria-labelledby="key-findings">
      <h2 id="key-findings">Key findings</h2>
      <ul>
        <li v-for="(f, i) in data.key_findings" :key="i">{{ f }}</li>
      </ul>
    </section>

    <div v-for="s in incomplete" :key="s.source" class="notice">
      <template v-if="s.running">
        <strong>The {{ s.source === "openalex" ? "OpenAlex" : s.source }} search is running:</strong>
        identifiers checked for {{ s.identifier_searched }} of {{ data.total_resources }} resources so far. It pauses
        when OpenAlex's free daily budget runs out and continues automatically when it resets. Refresh to see progress.
      </template>
      <template v-else>
        <strong>The {{ s.source === "openalex" ? "OpenAlex" : s.source }} search is not finished:</strong>
        identifiers checked for {{ s.identifier_searched }} of {{ data.total_resources }} resources.
        {{ s.stopped_reason }} Counts here are a lower bound.
      </template>
    </div>

    <div class="tiles">
      <div class="tile">
        <div class="value">{{ data.repository_mentions.count }}</div>
        <div class="label">publications whose text contains a repository handle (OpenAlex)</div>
      </div>
      <div class="tile">
        <div class="value">{{ data.unlinked.count }}</div>
        <div class="label">
          of them not linked to any specific resource ({{ data.unlinked.percent_of_mentions }}%)
        </div>
      </div>
      <div class="tile">
        <div class="value">{{ data.resources_with_evidence }}</div>
        <div class="label">
          resources with evidence of reuse ({{ data.percent_with_evidence }}% of {{ data.total_resources }})
        </div>
      </div>
      <div class="tile">
        <div class="value">{{ data.resources_with_high_confidence }}</div>
        <div class="label">resources cited by handle or ISLRN (high confidence)</div>
      </div>
      <div class="tile">
        <div class="value">{{ data.distinct_works }}</div>
        <div class="label">distinct works linked to a resource</div>
      </div>
    </div>

    <section class="card">
      <h2>Why some citing works are not linked to a resource</h2>
      <p class="sub">
        {{ data.unlinked.linked_count }} of the {{ data.repository_mentions.count }} publications that contain a
        repository handle are linked to at least one resource. The rest, by reason. Select a reason to see the works.
      </p>
      <BarList v-if="unlinkedBars.length" :items="unlinkedBars" />
      <p v-else class="muted">Every publication that mentions a handle is linked to a resource.</p>
      <div class="reasons">
        <details v-for="r in data.unlinked.reasons" :key="r.reason">
          <summary>{{ r.label }} ({{ r.count }})</summary>
          <ul class="small">
            <li v-for="w in r.works" :key="w.title + w.year">
              <a v-if="w.link" :href="w.link" target="_blank" rel="noopener">{{ w.title }}</a>
              <span v-else>{{ w.title }}</span>
              <span class="muted"> ({{ w.year ?? "?" }})</span>
              <span v-if="w.cites.length" class="muted">, cites {{ w.cites.join(", ") }}</span>
            </li>
          </ul>
        </details>
      </div>
    </section>

    <section class="card">
      <h2>Most reused resources</h2>
      <p class="sub">Number of distinct works with high or medium confidence evidence. Hover a bar for the split.</p>
      <BarList v-if="topBars.length" :items="topBars" />
      <p v-else class="muted">No evidence found yet. Run <code>repo-health find-reuse</code>.</p>
    </section>

    <section class="card">
      <h2>All resources with evidence</h2>
      <p class="sub">
        Select a row to see the works and exactly what matched. <strong>High</strong>: the work contains the
        resource's handle or ISLRN. <strong>Medium</strong>: its title or abstract contains the resource's exact,
        specific title. <strong>Possible</strong> (low confidence, not counted as reuse): a title match that may be a
        coincidence, or the paper that describes the resource.
      </p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Resource</th>
              <th>Type</th>
              <th>Languages</th>
              <th class="num">Works</th>
              <th class="num">High</th>
              <th class="num">Medium</th>
              <th class="num">Possible</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="r in data.resources" :key="r.handle">
              <tr
                class="clickable"
                tabindex="0"
                :aria-expanded="openHandle === r.handle"
                @click="toggle(r.handle)"
                @keydown.enter.prevent="toggle(r.handle)"
                @keydown.space.prevent="toggle(r.handle)"
              >
                <td>{{ openHandle === r.handle ? "▾" : "▸" }} {{ r.title }}</td>
                <td>{{ r.resource_type }}</td>
                <td>{{ r.languages.join(", ") }}</td>
                <td class="num">{{ r.works }}</td>
                <td class="num">{{ r.high_works }}</td>
                <td class="num">{{ r.medium_works }}</td>
                <td class="num muted">{{ r.low_works }}</td>
              </tr>
              <tr v-if="openHandle === r.handle">
                <td colspan="7" class="detail">
                  <p class="small">
                    <a :href="r.url" target="_blank" rel="noopener">Repository record {{ r.handle }}</a>
                  </p>
                  <p v-if="!detail" class="muted small">Loading evidence...</p>
                  <ul v-else class="works">
                    <li v-for="w in detail.works" :key="w.work_id">
                      <span class="badge" :class="w.confidence">{{ w.confidence === "low" ? "possible" : w.confidence }}</span>
                      <a :href="w.link" target="_blank" rel="noopener">{{ w.title || w.work_id }}</a>
                      <span class="muted"> ({{ w.year ?? "year unknown" }})</span>
                      <div v-for="(m, i) in w.matches" :key="i" class="match small">
                        <strong>{{ matchLabel[m.matched_on] ?? m.matched_on }}</strong> "{{ m.matched_text }}" via
                        {{ m.source === "openalex" ? "OpenAlex" : "Crossref" }}. <span class="muted">{{ m.evidence }}</span>
                        <div v-if="m.note" class="note">{{ m.note }}</div>
                      </div>
                    </li>
                  </ul>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>

    <section class="card">
      <h2>All publications that mention a repository handle</h2>
      <p class="sub">
        A repository wide check: these works contain a SADiLaR handle somewhere in their text
        ({{ data.repository_mentions.in_title_or_abstract }} in the title or abstract). Copies of datasets and the
        repository case study paper are excluded.
      </p>
      <button @click="showMentions = !showMentions">
        {{ showMentions ? "Hide" : "Show" }} {{ data.repository_mentions.count }} works
      </button>
      <ul v-if="showMentions" class="mentions small">
        <li v-for="w in data.repository_mentions.works" :key="w.link + w.title">
          <a :href="w.link" target="_blank" rel="noopener">{{ w.title }}</a>
          <span class="muted"> ({{ w.year ?? "?" }})</span>
        </li>
      </ul>
    </section>
  </template>
  <p v-else class="muted" style="margin-top: 18px">Loading...</p>
</template>

<style scoped>
.findings { border-left: 4px solid var(--accent); }
.findings ul { margin: 8px 0 0; padding-left: 20px; display: grid; gap: 6px; font-size: 1rem; }
.detail { background: var(--seq-0); }
.works { list-style: none; padding: 0; margin: 0; display: grid; gap: 12px; }
.works .badge { margin-right: 8px; }
.match { margin: 4px 0 0 4px; }
.note { margin-top: 2px; font-style: italic; color: var(--text-secondary); }
.reasons { margin-top: 14px; display: grid; gap: 6px; }
.reasons summary { cursor: pointer; font-size: 0.92rem; }
.reasons ul { margin: 6px 0 4px; padding-left: 22px; display: grid; gap: 3px; }
.mentions { margin: 14px 0 0; padding-left: 20px; columns: 2 380px; }
.mentions li { break-inside: avoid; margin-bottom: 4px; }
</style>
