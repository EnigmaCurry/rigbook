<script>
  // Tags and notes that belong to a station (callsign), not to a single QSO.
  // Changes save immediately; they are independent of the QSO form's Save.
  import { onDestroy } from "svelte";
  import { tagColor, tagStyle } from "./tagColors.js";

  export let call = "";
  // On the station page the callsign is already the subject; in the QSO form
  // the labels need to say these belong to the station, not the QSO.
  export let standalone = false;
  /** Out: text typed in the tag box but not added yet ("" if none) */
  export let pendingTag = "";

  let station = null; // { call, exists, notes, tags: [{id, name, color}] }
  let allTags = [];
  let loadedFor = "";
  let loadTimer;
  let tagInput = "";
  let focused = false;
  let open = false;
  let highlight = 0;
  let notes = "";
  let savedNotes = "";
  let error = "";
  let busy = false;

  // Mirror of the backend's base_callsign(): drop /P, /7, VE3/ etc.
  function baseCall(c) {
    const parts = (c || "").trim().toUpperCase().split("/").filter(Boolean);
    if (!parts.length) return "";
    const candidates = parts.filter(p => /\d/.test(p) && /[A-Z]/.test(p));
    if (!candidates.length) return parts[0];
    return candidates.reduce((best, p) => (p.length > best.length ? p : best));
  }

  $: base = baseCall(call);
  $: scheduleLoad(base);

  function scheduleLoad(b) {
    clearTimeout(loadTimer);
    if (b === loadedFor) return;
    // Text typed for the previous callsign must not carry over to this one
    tagInput = "";
    if (!b || b.length < 3 || !/\d/.test(b)) {
      station = null;
      loadedFor = "";
      return;
    }
    loadTimer = setTimeout(() => load(b), 400);
  }

  async function load(b) {
    try {
      const [sRes, tRes] = await Promise.all([
        fetch(`/api/stations/${encodeURIComponent(b)}`),
        fetch("/api/tags"),
      ]);
      if (!sRes.ok || !tRes.ok) return;
      const s = await sRes.json();
      const t = await tRes.json();
      if (b !== base) return; // callsign changed while loading
      station = s;
      allTags = t;
      notes = savedNotes = s.notes || "";
      loadedFor = b;
      error = "";
    } catch {}
  }

  async function refreshTags() {
    try {
      const res = await fetch("/api/tags");
      if (res.ok) allTags = await res.json();
    } catch {}
  }

  $: attached = new Set((station?.tags || []).map(t => t.name.toLowerCase()));
  $: query = tagInput.trim().replace(/\s+/g, " ");
  $: suggestions = buildSuggestions(query, allTags, attached);

  // Text left in the box that was never added: flag it once focus leaves,
  // and report it so the QSO form can refuse to submit until it's resolved.
  // (A name the station already has isn't pending: nothing would be lost.)
  $: pendingTag = station && loadedFor === base && !attached.has(query.toLowerCase()) ? query : "";
  $: pendingExists = allTags.some(t => t.name.toLowerCase() === query.toLowerCase());
  $: invalid = !!pendingTag && !focused;

  function buildSuggestions(q, tags, have) {
    const ql = q.toLowerCase();
    const list = tags
      .filter(t => !have.has(t.name.toLowerCase()))
      .filter(t => !ql || t.name.toLowerCase().includes(ql))
      .sort((a, b) => {
        // Prefix matches first, then alphabetical
        const ap = a.name.toLowerCase().startsWith(ql) ? 0 : 1;
        const bp = b.name.toLowerCase().startsWith(ql) ? 0 : 1;
        if (ap !== bp) return ap - bp;
        return a.name.localeCompare(b.name);
      })
      .slice(0, 8)
      .map(t => ({ name: t.name, color: t.color, create: false }));
    const exists = tags.some(t => t.name.toLowerCase() === ql);
    if (q && !exists && !q.includes("/") && q.length <= 40) {
      list.push({ name: q, color: null, create: true });
    }
    return list;
  }

  $: if (highlight >= suggestions.length) highlight = Math.max(0, suggestions.length - 1);

  async function addTag(s) {
    if (!s || busy || !base) return;
    busy = true;
    error = "";
    try {
      const res = await fetch(`/api/stations/${encodeURIComponent(base)}/tags`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: s.name, create: s.create }),
      });
      const data = await res.json();
      if (!res.ok) {
        error = data.detail || "Could not add tag";
      } else {
        station = data;
        tagInput = "";
        highlight = 0;
        if (s.create) await refreshTags();
      }
    } catch {
      error = "Could not add tag";
    }
    busy = false;
  }

  async function removeTag(name) {
    if (busy || !base) return;
    busy = true;
    error = "";
    try {
      const res = await fetch(
        `/api/stations/${encodeURIComponent(base)}/tags/${encodeURIComponent(name)}`,
        { method: "DELETE" },
      );
      if (res.ok) station = await res.json();
      else error = "Could not remove tag";
    } catch {
      error = "Could not remove tag";
    }
    busy = false;
  }

  async function saveNotes() {
    if (!base || loadedFor !== base) return;
    const value = notes.trim();
    if (value === savedNotes.trim()) return;
    try {
      const res = await fetch(`/api/stations/${encodeURIComponent(base)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes: value }),
      });
      if (res.ok) {
        station = await res.json();
        savedNotes = station.notes || "";
      } else {
        error = "Could not save station notes";
      }
    } catch {
      error = "Could not save station notes";
    }
  }

  function onTagKeydown(e) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      open = true;
      highlight = Math.min(highlight + 1, suggestions.length - 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      highlight = Math.max(highlight - 1, 0);
    } else if (e.key === "Enter") {
      // The form already prevents submit on Enter; pick the highlighted tag.
      e.preventDefault();
      if (query && attached.has(query.toLowerCase())) tagInput = ""; // already tagged
      else if (query && suggestions.length) addTag(suggestions[highlight]);
    } else if (e.key === "Escape") {
      if (open || tagInput) {
        // Don't let the form treat this Escape as "cancel QSO"
        e.stopPropagation();
        open = false;
        tagInput = "";
      }
    } else if (e.key === "Backspace" && !tagInput && station?.tags?.length) {
      removeTag(station.tags[station.tags.length - 1].name);
    }
  }

  function onNotesKeydown(e) {
    if (e.key === "Enter") {
      e.preventDefault();
      e.target.blur();
    } else if (e.key === "Escape" && notes !== savedNotes) {
      e.stopPropagation();
      notes = savedNotes;
    }
  }

  onDestroy(() => clearTimeout(loadTimer));
</script>

{#if station && loadedFor === base}
  <!-- Stop input events reaching the QSO form so tag edits don't mark the QSO dirty -->
  <div class="station-row" on:input|stopPropagation>
    <div class="st-field">
      <label for="station-tag-input" class:invalid>{standalone ? "Tags" : `Tags for ${base}`}</label>
      <div class="tag-box" class:focused={open} class:invalid>
        {#each station.tags as t (t.id)}
          <span class="chip" style={tagStyle(t)} title={t.name}>
            {t.name}
            <button type="button" class="chip-x" on:click={() => removeTag(t.name)} aria-label="Remove tag {t.name}" title="Remove tag">×</button>
          </span>
        {/each}
        <div class="tag-input-wrap">
          <input
            id="station-tag-input"
            type="text"
            bind:value={tagInput}
            placeholder={station.tags.length ? "Add tag…" : "Add tag (e.g. LICW)…"}
            maxlength="40"
            autocomplete="off"
            on:focus={() => { focused = true; open = true; }}
            on:blur={() => { focused = false; open = false; }}
            aria-invalid={invalid}
            aria-describedby={invalid ? "station-tag-error" : undefined}
            on:input={() => { open = true; highlight = 0; }}
            on:keydown={onTagKeydown}
          />
          {#if open && suggestions.length}
            <ul class="suggestions" role="listbox">
              {#each suggestions as s, i}
                <!-- svelte-ignore a11y-click-events-have-key-events -->
                <li
                  role="option"
                  aria-selected={i === highlight}
                  class:highlighted={i === highlight}
                  on:mousedown|preventDefault={() => addTag(s)}
                  on:mouseenter={() => { highlight = i; }}
                >
                  <span class="dot" style="background: {tagColor(s)}" aria-hidden="true"></span>
                  {#if s.create}
                    Create tag <strong>{s.name}</strong>
                  {:else}
                    {s.name}
                  {/if}
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      </div>
    </div>
    <div class="st-field wide">
      <label for="station-notes">{standalone ? "Notes (private)" : `Station notes (private, about ${base} — not this QSO)`}</label>
      <input id="station-notes" type="text" bind:value={notes} on:blur={saveNotes} on:keydown={onNotesKeydown} autocomplete="off" />
    </div>
    {#if invalid}
      <span class="st-error" id="station-tag-error">
        “{pendingTag}” wasn't added. Click back in and press Enter to {pendingExists ? "add" : "create"} it, or clear it.
      </span>
    {:else if error}<span class="st-error">{error}</span>{/if}
  </div>
{/if}

<style>
  .station-row {
    display: flex;
    gap: 0.5rem;
    margin-bottom: 0.5rem;
    flex-wrap: wrap;
    align-items: flex-end;
    width: 100%;
  }

  .st-field {
    display: flex;
    flex-direction: column;
    flex: 1;
    min-width: 200px;
  }
  .st-field.wide {
    flex: 2;
    min-width: 240px;
  }

  label {
    font-size: 0.75rem;
    color: var(--text-muted);
    margin-bottom: 2px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  input {
    background: var(--bg-input);
    border: 1px solid var(--border-input);
    color: var(--text);
    padding: 0.35rem 0.5rem;
    font-family: inherit;
    font-size: 0.9rem;
    border-radius: 3px;
  }
  input:focus {
    outline: none;
    border-color: var(--accent);
  }

  .tag-box {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem;
    background: var(--bg-input);
    border: 1px solid var(--border-input);
    border-radius: 3px;
    padding: 0.15rem 0.25rem;
    min-height: 2rem;
    box-sizing: border-box;
  }
  .tag-box.focused {
    border-color: var(--accent);
  }
  /* Same treatment as the QSO form's missing required fields */
  .tag-box.invalid {
    border-color: #cc4444;
    box-shadow: inset 3px 0 0 #cc4444;
  }
  label.invalid {
    color: #cc4444;
  }

  .tag-input-wrap {
    position: relative;
    flex: 1;
    min-width: 7rem;
  }
  .tag-input-wrap input {
    border: none;
    background: transparent;
    width: 100%;
    box-sizing: border-box;
    padding: 0.2rem 0.25rem;
  }

  .chip {
    display: inline-flex;
    align-items: center;
    gap: 0.2rem;
    padding: 0.05rem 0.15rem 0.05rem 0.45rem;
    border-radius: 999px;
    font-size: 0.75rem;
    font-weight: bold;
    background: var(--btn-secondary);
    color: var(--text);
    border: 1px solid var(--border);
    white-space: nowrap;
  }
  .chip-x {
    background: none;
    border: none;
    color: inherit;
    cursor: pointer;
    padding: 0 0.3rem;
    font-size: 0.9rem;
    line-height: 1;
    opacity: 0.7;
    border-radius: 999px;
  }
  .chip-x:hover,
  .chip-x:focus-visible {
    opacity: 1;
    background: rgba(0, 0, 0, 0.2);
    outline: none;
  }

  .suggestions {
    position: absolute;
    top: 100%;
    left: 0;
    z-index: 20;
    min-width: 14rem;
    margin: 2px 0 0;
    padding: 0.2rem 0;
    list-style: none;
    background: var(--menu-bg, var(--bg-card));
    border: 1px solid var(--border);
    border-radius: 3px;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35);
  }
  .dot {
    display: inline-block;
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    margin-right: 0.4rem;
    vertical-align: baseline;
  }
  .suggestions li {
    padding: 0.3rem 0.6rem;
    font-size: 0.85rem;
    cursor: pointer;
    color: var(--text);
  }
  .suggestions li.highlighted {
    background: var(--accent);
    color: var(--accent-text);
  }

  .st-error {
    color: var(--accent-error, #cc4444);
    font-size: 0.8rem;
    align-self: center;
  }
</style>
