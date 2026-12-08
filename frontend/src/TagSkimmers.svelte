<script>
  // One Hunting section per enabled tag: live spots (RBN/HamAlert + POTA)
  // for stations carrying that tag. A station with several enabled tags
  // appears once, in the highest section of the user's order.
  import { onMount, onDestroy, createEventDispatcher } from "svelte";
  import { bandColor, bandTextColor } from "./bandColors.js";
  import { locationStr, timeAgo } from "./qrzLookup.js";
  import { tagStyle } from "./tagColors.js";
  import Icon from "@iconify/svelte";
  import CardCall from "./CardCall.svelte";
  import iconTree from "@iconify-icons/twemoji/evergreen-tree";

  const dispatch = createEventDispatcher();

  export let filterMode = "";
  export let filterBands = new Set();
  export let potaEnabled = true;
  export let paused = false;
  /** Enabled tags in section order: [{id, name, color}, ...] */
  export let sections = [];
  /** Every tag (spots are fetched for all of them so off chips get counts too) */
  export let allTags = [];
  /** Leave tagged stations who are activating a park to the POTA list */
  export let deprioritizePota = false;
  /** Out: live spot count per tag id, for the Hunting tag chips. For an
   *  enabled tag it's what its section shows; for a disabled one, how many
   *  spots carry the tag (after the band/mode/POTA filters). */
  export let counts = {};
  /** Out: spots in enabled sections whose station is activating on POTA,
   *  i.e. what "Activators only in POTA" hides (or would hide, if off). */
  export let activatorCount = 0;

  let spots = [];
  let pollInterval;
  let seenKeys = new Set();
  let newKeys = new Set();
  let workedToday = new Set();

  const BAND_RANGES = {
    "160m": [1800, 2000], "80m": [3500, 4000], "60m": [5330, 5410],
    "40m": [7000, 7300], "30m": [10100, 10150], "20m": [14000, 14350],
    "17m": [18068, 18168], "15m": [21000, 21450], "12m": [24890, 24990],
    "10m": [28000, 29700], "6m": [50000, 54000], "2m": [144000, 148000],
  };

  function freqToBand(freqKhz) {
    const f = parseFloat(freqKhz);
    if (isNaN(f)) return "";
    for (const [band, [lo, hi]] of Object.entries(BAND_RANGES)) {
      if (f >= lo && f <= hi) return band;
    }
    return "";
  }

  const MODE_NORMALIZE = { "USB": "SSB", "LSB": "SSB", "CW-R": "CW", "CWR": "CW", "RTTY-R": "RTTY" };
  function normalizeMode(m) {
    const u = (m || "").toUpperCase();
    return MODE_NORMALIZE[u] || u;
  }

  function baseCall(c) {
    const parts = (c || "").trim().toUpperCase().split("/").filter(Boolean);
    if (!parts.length) return "";
    const candidates = parts.filter(p => /\d/.test(p) && /[A-Z]/.test(p));
    if (!candidates.length) return parts[0];
    return candidates.reduce((best, p) => (p.length > best.length ? p : best));
  }

  function spotKey(s) {
    return `${baseCall(s.callsign)}|${s.band}|${normalizeMode(s.mode)}`;
  }

  function isWorked(s) {
    return workedToday.has(spotKey(s));
  }

  // Group into sections: each spot goes to the first enabled tag (in the
  // user's order) that its station carries.
  $: dropActivators = deprioritizePota && potaEnabled;
  $: grouped = group(spots, sections, dropActivators, filterMode);
  $: counts = countAll(spots, allTags, grouped, dropActivators, filterMode);
  $: activatorCount = potaEnabled ? countActivators(spots, sections, filterMode) : 0;

  function countActivators(all, secs, mode) {
    const enabled = new Set(secs.map(t => t.id));
    let n = 0;
    for (const s of all) {
      if (!s.on_pota || !visible(s, false, mode)) continue;
      if ((s.tags || []).some(t => enabled.has(t.id))) n++;
    }
    return n;
  }

  function visible(s, dropActs, mode) {
    if (dropActs && s.on_pota) return false;
    if (mode && normalizeMode(s.mode) !== normalizeMode(mode)) return false;
    return true;
  }

  function countAll(all, tags, groups, dropActs, mode) {
    const out = {};
    for (const t of tags) out[t.id] = 0;
    for (const s of all) {
      if (!visible(s, dropActs, mode)) continue;
      for (const t of s.tags || []) if (t.id in out) out[t.id]++;
    }
    // Enabled tags: match what their section actually shows (deduplicated)
    for (const g of groups) out[g.tag.id] = g.spots.length;
    return out;
  }

  function group(all, secs, dropActivators, mode) {
    const out = secs.map(tag => ({ tag, spots: [] }));
    const index = new Map(secs.map((t, i) => [t.id, i]));
    for (const s of all) {
      if (!visible(s, dropActivators, mode)) continue;
      let best = Infinity;
      for (const t of s.tags || []) {
        const i = index.get(t.id);
        if (i !== undefined && i < best) best = i;
      }
      if (best !== Infinity) out[best].spots.push(s);
    }
    return out;
  }

  // Re-render when worked-today set changes
  $: if (workedToday) { spots = [...spots]; }

  async function fetchSpots() {
    if (!allTags.length) { spots = []; return; }
    try {
      const params = new URLSearchParams();
      for (const t of allTags) params.append("tag", t.id);
      if (filterBands.size > 0) params.set("band", [...filterBands].join(","));
      if (!potaEnabled) params.set("pota", "false");
      const res = await fetch(`/api/spots/tagged?${params}`);
      if (!res.ok) return;
      const fresh = await res.json();
      if (seenKeys.size > 0) {
        const justNew = new Set();
        for (const s of fresh) {
          const k = spotKey(s);
          if (!seenKeys.has(k)) justNew.add(k);
        }
        newKeys = justNew;
        if (justNew.size > 0) setTimeout(() => { newKeys = new Set(); }, 15000);
      }
      for (const s of fresh) seenKeys.add(spotKey(s));
      spots = fresh;
    } catch {}
  }

  async function fetchWorkedToday() {
    try {
      const res = await fetch("/api/contacts/today");
      if (!res.ok) return;
      const contacts = await res.json();
      const keys = new Set();
      for (const c of contacts) {
        keys.add(`${baseCall(c.call)}|${freqToBand(c.freq)}|${normalizeMode(c.mode)}`);
      }
      workedToday = keys;
    } catch {}
  }

  function addQso(s) {
    if (s.pota) {
      dispatch("addqso", {
        activator: String(s.callsign || ""),
        frequency: String(s.frequency || ""),
        mode: String(s.mode || ""),
        reference: String(s.pota.reference || ""),
        grid4: String(s.pota.grid4 || ""),
        locationDesc: String(s.pota.locationDesc || ""),
        skcc: String(s.skcc || ""),
      });
    } else {
      dispatch("addqso", s);
    }
  }

  export function refresh() {
    fetchSpots();
    fetchWorkedToday();
  }

  // Re-fetch when the band filter, POTA setting or set of tags changes
  // (toggling or reordering sections only regroups; no fetch needed)
  let prevKey = fetchKey(filterBands, potaEnabled, allTags);
  $: {
    const key = fetchKey(filterBands, potaEnabled, allTags);
    if (key !== prevKey) {
      prevKey = key;
      fetchSpots();
    }
  }

  function fetchKey(bands, pota, secs) {
    return [[...bands].sort().join(","), pota, secs.map(t => t.id).sort((a, b) => a - b).join(",")].join("|");
  }

  onMount(() => {
    refresh();
    pollInterval = setInterval(() => { if (!paused) refresh(); }, 10000);
  });

  onDestroy(() => clearInterval(pollInterval));
</script>

{#each grouped as g (g.tag.id)}
  {#if g.spots.length > 0}
  <div class="tag-skimmer">
    <h2><span class="section-tag" style={tagStyle(g.tag)}>{g.tag.name}</span> ({g.spots.length}){#if paused} - Paused{/if}</h2>
    <div class="grid">
      {#each g.spots as spot (`${spot.callsign}|${spot.band}|${spot.mode}|${spot.source}`)}
        <div class="card" class:new-spot={newKeys.has(spotKey(spot))} class:worked={isWorked(spot)}>
          <div class="card-header">
            <span class="callsign" class:worked-call={isWorked(spot)}>
              <CardCall call={spot.callsign} worked={isWorked(spot)} on:open={e => dispatch("openstation", e.detail)} on:add={() => addQso(spot)}>{#if spot.pota} <Icon icon={iconTree} width={14} inline={true} />{/if}</CardCall>
            </span>
            <span class="badge mode">{spot.mode || "?"}</span>
            <span class="badge band" style="background: {bandColor(spot.band)}; color: {bandTextColor(spot.band)}">{spot.band || "?"}</span>
          </div>
          <div class="tags">
            {#each spot.tags as t (t.id)}<span class="chip" style={tagStyle(t)}>{t.name}</span>{/each}
          </div>
          <div class="card-body">
            <!-- svelte-ignore a11y-click-events-have-key-events -->
            <!-- svelte-ignore a11y-no-static-element-interactions -->
            <span class="freq clickable" on:click={() => dispatch("tune", spot)} title="Tune radio">{spot.frequency} KHz</span>
            {#if spot.skcc}<span class="muted">SKCC #{spot.skcc}</span>{/if}
          </div>
          {#if spot.pota}
            <div class="card-body">
              <span class="park" title="{spot.pota.reference} — {spot.pota.name}">{spot.pota.reference} {spot.pota.name}</span>
            </div>
          {/if}
          <div class="card-body">
            <span class="muted ellipsis">{locationStr(spot) || spot.pota?.locationDesc || ""}</span>
          </div>
          <div class="card-footer">
            <span>{spot.source}{spot.distance_mi != null ? ` · ${spot.distance_mi}mi` : ""}{spot.closest_snr != null ? ` ${spot.closest_snr}dB` : ""}</span>
            <span>{timeAgo(spot.received_at)}</span>
          </div>
        </div>
      {/each}
    </div>
  </div>
  {/if}
{/each}

<style>
  .tag-skimmer {
    width: 100%;
    margin-top: 1.5rem;
    margin-bottom: 1.5rem;
  }

  h2 {
    color: var(--accent);
    font-size: 1.1rem;
    margin: 0 0 0.75rem 0;
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .section-tag {
    padding: 0.05rem 0.6rem;
    border-radius: 999px;
    font-size: 1rem;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 0.5rem;
  }

  .card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.5rem 0.65rem;
    font-size: 0.8rem;
  }

  .card.new-spot {
    animation: flash 1.5s ease-in-out 5;
    border-color: var(--accent);
  }

  @keyframes flash {
    0%, 100% { background: var(--bg-card); }
    50% { background: var(--row-editing); }
  }

  .card.worked {
    opacity: 0.5;
    border-color: var(--border);
  }

  .worked-call {
    color: var(--text-dim);
  }

  .card-header {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.3rem;
  }

  .callsign {
    font-weight: bold;
    color: var(--accent);
    font-size: 0.9rem;
  }

  .badge {
    padding: 0.1rem 0.4rem;
    border-radius: 2px;
    font-size: 0.7rem;
    font-weight: bold;
  }
  .badge.mode {
    background: var(--btn-secondary);
    color: var(--text);
    margin-left: auto;
  }

  .tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
    margin-bottom: 0.3rem;
  }
  .chip {
    padding: 0.05rem 0.45rem;
    border-radius: 999px;
    font-size: 0.7rem;
    font-weight: bold;
  }

  .card-body {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.2rem;
    min-width: 0;
  }

  .freq {
    font-weight: bold;
    color: var(--accent-vfo, var(--accent));
    font-variant-numeric: tabular-nums;
  }

  .muted {
    color: var(--text-muted);
    font-size: 0.75rem;
  }

  .park,
  .ellipsis {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .park {
    color: var(--text);
    font-size: 0.75rem;
  }

  .clickable {
    cursor: pointer;
  }
  .clickable:hover {
    text-decoration: underline;
  }

  .card-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    color: var(--text-dim);
    font-size: 0.7rem;
    margin-top: 0.2rem;
  }
</style>
