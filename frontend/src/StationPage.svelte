<script>
  // Per-station page: QRZ details, our own tags/notes, and every QSO with
  // this station (matched by base callsign, so /P etc. are included).
  import { createEventDispatcher } from "svelte";
  import { bandColor, bandTextColor } from "./bandColors.js";
  import StationTags from "./StationTags.svelte";

  export let call = "";
  /** Shown in a modal (Hunting): "Close" instead of "Back", a link to the
   *  full page, and station links switch the modal instead of navigating.
   *  Escape is left to the modal's owner. */
  export let modal = false;

  const dispatch = createEventDispatcher();

  let qrz = null;
  let qrzError = "";
  let qrzLoading = false;
  let contacts = [];
  let contactsLoading = false;
  let loadedFor = "";

  const BANDS = [
    ["160m", 1800, 2000], ["80m", 3500, 4000], ["60m", 5330, 5410],
    ["40m", 7000, 7300], ["30m", 10100, 10150], ["20m", 14000, 14350],
    ["17m", 18068, 18168], ["15m", 21000, 21450], ["12m", 24890, 24990],
    ["10m", 28000, 29700], ["6m", 50000, 54000], ["2m", 144000, 148000],
  ];
  const BAND_ORDER = BANDS.map(b => b[0]);

  function freqToBand(f) {
    const n = parseFloat(f);
    if (isNaN(n)) return "";
    const b = BANDS.find(([, lo, hi]) => n >= lo && n <= hi);
    return b ? b[0] : "";
  }

  // Mirror of the backend's base_callsign()
  function baseCall(c) {
    const parts = (c || "").trim().toUpperCase().split("/").filter(Boolean);
    if (!parts.length) return "";
    const candidates = parts.filter(p => /\d/.test(p) && /[A-Z]/.test(p));
    if (!candidates.length) return parts[0];
    return candidates.reduce((best, p) => (p.length > best.length ? p : best));
  }

  $: base = baseCall(call);
  $: if (base && base !== loadedFor) load(base);

  async function load(b) {
    loadedFor = b;
    qrz = null;
    contacts = [];
    loadQrz(b, false);
    loadContacts(b);
  }

  async function loadQrz(b, refresh) {
    qrzLoading = true;
    qrzError = "";
    try {
      const res = await fetch(`/api/qrz/lookup/${encodeURIComponent(b)}${refresh ? "?refresh=true" : ""}`);
      const data = await res.json();
      if (b !== base) return;
      if (data.error) { qrzError = data.error; qrz = null; }
      else qrz = data;
    } catch {
      if (b === base) qrzError = "QRZ lookup failed";
    }
    qrzLoading = false;
  }

  async function loadContacts(b) {
    contactsLoading = true;
    try {
      const res = await fetch(`/api/stations/${encodeURIComponent(b)}/contacts`);
      if (res.ok && b === base) contacts = await res.json();
    } catch {}
    contactsLoading = false;
  }

  // Escape goes back, unless typing in a field (fields use Escape themselves)
  function onWindowKeydown(e) {
    if (e.key !== "Escape" || e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey) return;
    const tag = e.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target?.isContentEditable) return;
    if (document.querySelector(".modal-backdrop")) return; // let open modals handle it
    dispatch("back");
  }

  /** Reload the QSO list (e.g. after a QSO was edited elsewhere). */
  export function refresh() {
    if (base) loadContacts(base);
  }

  // --- Summary ---
  $: bandsWorked = [...new Set(contacts.map(c => freqToBand(c.freq)).filter(Boolean))]
    .sort((a, b) => BAND_ORDER.indexOf(a) - BAND_ORDER.indexOf(b));
  $: modesWorked = [...new Set(contacts.map(c => (c.mode || "").toUpperCase()).filter(Boolean))].sort();
  $: parksWorked = [...new Set(contacts.map(c => c.pota_park).filter(Boolean))].sort();
  $: callsUsed = [...new Set(contacts.map(c => c.call.toUpperCase()))].filter(c => c !== base).sort();
  $: firstQso = contacts.length ? contacts[contacts.length - 1].timestamp : null;
  $: lastQso = contacts.length ? contacts[0].timestamp : null;

  function utc(ts) {
    if (!ts) return "";
    try {
      return new Date(ts).toISOString().replace("T", " ").substring(0, 16) + "z";
    } catch {
      return ts;
    }
  }

  function dateOnly(ts) {
    return ts ? utc(ts).substring(0, 10) : "";
  }

  function relDays(ts) {
    if (!ts) return "";
    const days = Math.floor((Date.now() - new Date(ts).getTime()) / 86400000);
    if (days <= 0) return "today";
    if (days === 1) return "yesterday";
    if (days < 60) return `${days} days ago`;
    const months = Math.floor(days / 30.44);
    if (months < 24) return `${months} months ago`;
    return `${Math.floor(days / 365.25)} years ago`;
  }

  function formatFreq(f) {
    const n = parseFloat(f);
    return isNaN(n) ? f || "" : n.toFixed(1);
  }

  // QRZ dates come as YYYY-MM-DD
  function expired(d) {
    return d && /^\d{4}-\d{2}-\d{2}$/.test(d) && new Date(d + "T00:00:00Z") < new Date();
  }

  function safeUrl(u) {
    if (!u) return "";
    return /^https?:\/\//i.test(u) ? u : `https://${u}`;
  }

  // QRZ may file this call under the operator's current callsign
  $: qrzCall = qrz?.call ? baseCall(qrz.call) : "";
  $: movedTo = qrzCall && qrzCall !== base ? qrzCall : "";

  $: location = qrz ? [qrz.qth, qrz.county ? `${qrz.county} Co.` : "", qrz.state, qrz.country].filter(Boolean).join(", ") : "";
  $: qslMethods = qrz ? [qrz.lotw && "LoTW", qrz.eqsl && "eQSL", qrz.mail_qsl && "Paper"].filter(Boolean) : [];
</script>

<svelte:window on:keydown={onWindowKeydown} />

<div class="station-page">
  <header class="head">
    <div class="title">
      <button type="button" class="btn-back" on:click={() => dispatch("back")} title="{modal ? 'Close' : 'Back'} (Esc)">{modal ? "✕ Close" : "← Back"}</button>
      <h2>{base}</h2>
      {#if qrz?.name}
        <span class="op-name">{qrz.name}{#if qrz.nickname && !qrz.name.includes(qrz.nickname)} “{qrz.nickname}”{/if}</span>
      {/if}
    </div>
    <div class="head-actions">
      <button type="button" class="btn-small" on:click={async () => { await loadQrz(base, true); loadContacts(base); }} disabled={qrzLoading} title="Fetch fresh data from QRZ (ignores the 7-day cache)">
        {qrzLoading ? "Loading…" : "Refresh QRZ"}
      </button>
      {#if modal}<a class="ext" href="#/station/{encodeURIComponent(base)}" title="Open {base} as a full page">Full page</a>{/if}
      <a class="ext" href="https://www.qrz.com/db/{base}" target="_blank" rel="noopener">QRZ.com ↗</a>
    </div>
  </header>

  {#if movedTo}
    <p class="banner">
      QRZ lists {base} under <strong>{movedTo}</strong>. Tags and notes are kept per callsign;
      <a href="#/station/{encodeURIComponent(movedTo)}" on:click={e => { if (modal) { e.preventDefault(); dispatch("openstation", movedTo); } }}>open {movedTo}</a> for the current station.
      QSOs under both calls are shown below either way.
    </p>
  {/if}

  <div class="top-grid">
    <section class="card qrz-card">
      <h3>QRZ</h3>
      {#if qrzError}
        <p class="muted">
          {qrzError}{#if qrzError.startsWith("Set ")} — <a href="#/settings/station">Settings</a>{/if}
        </p>
      {:else if !qrz && qrzLoading}
        <p class="muted">Looking up {base}…</p>
      {:else if qrz}
        <div class="qrz-body">
          {#if qrz.image}
            <a href={qrz.image} target="_blank" rel="noopener" class="photo-link">
              <img class="photo" src={qrz.image} alt="{base} on QRZ" loading="lazy" referrerpolicy="no-referrer" />
            </a>
          {/if}
          <dl>
            {#if location}<dt>Location</dt><dd>{location}</dd>{/if}
            {#if qrz.grid}<dt>Grid</dt><dd>{qrz.grid}</dd>{/if}
            {#if qrz.dxcc != null}<dt>DXCC</dt><dd>{qrz.dxcc}{#if qrz.dxcc_name} — {qrz.dxcc_name}{/if}</dd>{/if}
            {#if qrz.license_class}<dt>Class</dt><dd>{qrz.license_class}</dd>{/if}
            {#if qrz.license_expires}
              <dt>License</dt>
              <dd class:warn={expired(qrz.license_expires)}>expires {qrz.license_expires}{#if expired(qrz.license_expires)} (expired){/if}</dd>
            {/if}
            {#if qslMethods.length || qrz.qsl_manager}
              <dt>QSL</dt>
              <dd>{qslMethods.join(", ")}{#if qrz.qsl_manager}{qslMethods.length ? " · " : ""}via {qrz.qsl_manager}{/if}</dd>
            {/if}
            {#if qrz.aliases}<dt>Aliases</dt><dd>{qrz.aliases}</dd>{/if}
            {#if qrz.email}<dt>Email</dt><dd><a href="mailto:{qrz.email}">{qrz.email}</a></dd>{/if}
            {#if qrz.url}<dt>Web</dt><dd><a href={safeUrl(qrz.url)} target="_blank" rel="noopener">{qrz.url}</a></dd>{/if}
          </dl>
        </div>
        {#if qrz.license_class === undefined}
          <p class="muted small">Cached before extended QRZ details were saved. Use Refresh QRZ for more.</p>
        {/if}
      {/if}
    </section>

    <section class="card">
      <h3>Your notes</h3>
      <StationTags call={base} standalone />
    </section>

    <section class="card">
      <h3>Summary</h3>
      {#if contactsLoading && !contacts.length}
        <p class="muted">Loading…</p>
      {:else if !contacts.length}
        <p class="muted">No QSOs with {base} in this logbook yet.</p>
      {:else}
        <dl>
          <dt>QSOs</dt><dd>{contacts.length}</dd>
          <dt>First</dt><dd>{dateOnly(firstQso)} <span class="muted">({relDays(firstQso)})</span></dd>
          {#if contacts.length > 1}<dt>Last</dt><dd>{dateOnly(lastQso)} <span class="muted">({relDays(lastQso)})</span></dd>{/if}
          <dt>Bands</dt>
          <dd class="badges">{#each bandsWorked as b}<span class="badge" style="background: {bandColor(b)}; color: {bandTextColor(b)}">{b}</span>{/each}</dd>
          <dt>Modes</dt><dd>{modesWorked.join(", ")}</dd>
          {#if parksWorked.length}<dt>Parks</dt><dd>{parksWorked.join(", ")}</dd>{/if}
          {#if callsUsed.length}<dt>Logged as</dt><dd>{callsUsed.join(", ")}</dd>{/if}
        </dl>
      {/if}
    </section>
  </div>

  {#if contacts.length}
    <section class="log">
      <h3>QSOs ({contacts.length})</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Date (UTC)</th>
              <th>Call</th>
              <th>Band</th>
              <th class="num">KHz</th>
              <th>Mode</th>
              <th>Sent</th>
              <th>Rcvd</th>
              <th>Park</th>
              <th>Comments / notes</th>
            </tr>
          </thead>
          <tbody>
            {#each contacts as c (c.id)}
              {@const band = freqToBand(c.freq)}
              <tr tabindex="0" on:click={() => dispatch("editcontact", c.id)} on:keydown={e => { if (e.key === "Enter") dispatch("editcontact", c.id); }} title="Edit this QSO">
                <td class="nowrap">{utc(c.timestamp)}</td>
                <td class="nowrap">{c.call}{#if baseCall(c.call) !== base}<span class="alias-mark" title="Logged under {baseCall(c.call)}, which QRZ lists as the same operator"> alias</span>{/if}</td>
                <td>{#if band}<span class="badge" style="background: {bandColor(band)}; color: {bandTextColor(band)}">{band}</span>{/if}</td>
                <td class="num">{formatFreq(c.freq)}</td>
                <td>{c.mode || ""}</td>
                <td>{c.rst_sent || ""}</td>
                <td>{c.rst_recv || ""}</td>
                <td class="nowrap">{c.pota_park || ""}</td>
                <td class="text">
                  {c.comments || ""}{#if c.notes}<span class="note">{c.comments ? " · " : ""}{c.notes}</span>{/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </section>
  {/if}
</div>

<style>
  .station-page {
    width: 100%;
    max-width: 1100px;
    margin: 0 auto;
    padding: 0.5rem 0 2rem;
    box-sizing: border-box;
  }

  .head {
    display: flex;
    align-items: flex-end;
    justify-content: space-between;
    gap: 1rem;
    flex-wrap: wrap;
    margin-bottom: 0.75rem;
  }
  .title {
    display: flex;
    align-items: baseline;
    gap: 0.75rem;
    flex-wrap: wrap;
    min-width: 0;
  }
  h2 {
    margin: 0;
    font-size: 1.6rem;
    color: var(--accent-callsign, var(--accent));
    letter-spacing: 0.03em;
  }
  .btn-back {
    align-self: center;
    font-size: 0.85rem;
    padding: 0.25rem 0.65rem;
    margin-right: 0.25rem;
  }
  .op-name {
    font-size: 1.05rem;
    color: var(--text);
  }
  .head-actions {
    display: flex;
    align-items: center;
    gap: 0.75rem;
  }
  .btn-small {
    font-size: 0.8rem;
    padding: 0.25rem 0.6rem;
  }
  .ext {
    color: var(--accent);
    font-size: 0.85rem;
    text-decoration: none;
    white-space: nowrap;
  }
  .ext:hover {
    text-decoration: underline;
  }

  .top-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
    gap: 0.75rem;
    margin-bottom: 1rem;
  }

  .card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 4px;
    padding: 0.6rem 0.8rem;
    min-width: 0;
  }
  h3 {
    margin: 0 0 0.5rem;
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-muted);
  }

  .qrz-body {
    display: flex;
    gap: 0.75rem;
    align-items: flex-start;
  }
  .photo-link {
    flex-shrink: 0;
  }
  .photo {
    width: 96px;
    max-height: 128px;
    object-fit: cover;
    border-radius: 3px;
    border: 1px solid var(--border);
    display: block;
  }

  dl {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: 0.25rem 0.75rem;
    margin: 0;
    font-size: 0.85rem;
    min-width: 0;
  }
  dt {
    color: var(--text-muted);
  }
  dd {
    margin: 0;
    color: var(--text);
    overflow-wrap: anywhere;
  }
  dd a {
    color: var(--accent);
  }
  dd.warn {
    color: var(--accent-error, #cc4444);
  }

  .badges {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
  }
  .badge {
    padding: 0.05rem 0.4rem;
    border-radius: 2px;
    font-size: 0.7rem;
    font-weight: bold;
  }

  .muted {
    color: var(--text-muted);
    font-size: 0.85rem;
    margin: 0;
  }
  .muted.small {
    font-size: 0.75rem;
    margin-top: 0.5rem;
  }

  .log h3 {
    margin-bottom: 0.4rem;
  }
  .table-wrap {
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 4px;
  }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 0.82rem;
  }
  th {
    text-align: left;
    font-weight: normal;
    color: var(--text-muted);
    font-size: 0.75rem;
    padding: 0.35rem 0.5rem;
    border-bottom: 1px solid var(--border);
    background: var(--bg-card);
    white-space: nowrap;
  }
  td {
    padding: 0.3rem 0.5rem;
    border-bottom: 1px solid var(--border);
    color: var(--text);
    vertical-align: top;
  }
  tbody tr {
    cursor: pointer;
  }
  tbody tr:hover,
  tbody tr:focus-visible {
    background: var(--row-hover);
    outline: none;
  }
  .num {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }
  .nowrap {
    white-space: nowrap;
  }
  .text {
    min-width: 12rem;
  }
  .banner {
    background: var(--bg-card);
    border: 1px solid var(--accent);
    border-radius: 4px;
    padding: 0.5rem 0.75rem;
    margin: 0 0 0.75rem;
    font-size: 0.85rem;
    color: var(--text);
  }
  .banner a {
    color: var(--accent);
  }
  .alias-mark {
    color: var(--text-muted);
    font-size: 0.7rem;
    font-style: italic;
  }
  .note {
    color: var(--text-muted);
    font-style: italic;
  }
</style>
