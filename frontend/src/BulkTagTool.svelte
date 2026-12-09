<script>
  // Bulk tagging: paste (or load) a list of callsigns, pick tags, preview,
  // then apply. Optionally remove those tags from everyone not in the list.
  import { onMount, createEventDispatcher } from "svelte";
  import { tagStyle } from "./tagColors.js";

  const dispatch = createEventDispatcher();

  let text = "";
  let allTags = [];
  let selected = []; // tag names, in the order picked
  let newTag = "";
  let removeOthers = false;
  let busy = false;
  let error = "";
  let preview = null; // dry-run response for the current inputs
  let previewKey = "";
  let done = null; // last applied result
  let fileInput;

  export async function reloadTags() {
    try {
      const res = await fetch("/api/tags");
      if (res.ok) allTags = await res.json();
    } catch {}
  }

  const lc = s => s.toLowerCase();
  $: selectedSet = new Set(selected.map(lc));
  $: newNames = selected.filter(n => !allTags.some(t => lc(t.name) === lc(n)));

  // Any change to the inputs invalidates the preview
  $: inputKey = JSON.stringify([text, selected.map(lc).sort(), removeOthers]);
  $: if (preview && inputKey !== previewKey) preview = null;

  function toggle(name) {
    done = null;
    selected = selectedSet.has(lc(name)) ? selected.filter(n => lc(n) !== lc(name)) : [...selected, name];
  }

  function addNewTag() {
    const name = newTag.trim().replace(/\s+/g, " ");
    if (!name) return;
    if (name.includes("/")) { error = "Tag name cannot contain '/'"; return; }
    error = "";
    const existing = allTags.find(t => lc(t.name) === lc(name));
    const n = existing ? existing.name : name;
    if (!selectedSet.has(lc(n))) selected = [...selected, n];
    newTag = "";
  }

  function onNewTagKeydown(e) {
    if (e.key === "Enter") { e.preventDefault(); addNewTag(); }
  }

  async function loadFile(e) {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const content = await file.text();
      text = text.trim() ? `${text.trimEnd()}\n${content}` : content;
      done = null;
    } catch {
      error = "Could not read that file";
    }
    e.target.value = "";
  }

  async function run(dryRun) {
    if (newTag.trim()) addNewTag();
    error = "";
    busy = true;
    try {
      const res = await fetch("/api/tags/bulk", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ calls: text, tags: selected, remove_from_others: removeOthers, dry_run: dryRun }),
      });
      const data = await res.json();
      if (!res.ok) { error = data.detail || "Bulk tag failed"; return; }
      if (dryRun) {
        preview = data;
        previewKey = inputKey;
        done = null;
      } else {
        done = data;
        preview = null;
        await reloadTags();
        dispatch("applied", data);
      }
    } catch {
      error = "Bulk tag failed";
    } finally {
      busy = false;
    }
  }

  function tagFor(name) {
    return allTags.find(t => lc(t.name) === lc(name)) || { name, color: null };
  }

  $: totalRemove = preview ? preview.tags.reduce((n, t) => n + t.remove, 0) : 0;
  $: totalAdd = preview ? preview.tags.reduce((n, t) => n + t.add, 0) : 0;
  $: canPreview = !busy && text.trim() && (selected.length || newTag.trim());

  const plural = (n, word, many = `${word}s`) => `${n} ${n === 1 ? word : many}`;

  onMount(reloadTags);
</script>

<p class="hint">
  Tag a whole list of callsigns at once: a club roster, a net list, a spreadsheet column. Paste them with any
  separators (commas, spaces, new lines). Anything that isn't a callsign is skipped, and <code>/P</code>-style
  suffixes are ignored.
</p>

<div class="field">
  <div class="label-row">
    <label for="bulk-calls">Callsigns</label>
    <button type="button" class="link" on:click={() => fileInput.click()}>Load .txt / .csv file…</button>
    <input bind:this={fileInput} type="file" accept=".txt,.csv,text/plain,text/csv" on:change={loadFile} hidden />
  </div>
  <textarea id="bulk-calls" rows="6" bind:value={text} on:input={() => (done = null)} placeholder={"W1ABC\nK7XYZ, N4QRS\nVE3/W2DEF/P ..."} spellcheck="false"></textarea>
</div>

<div class="field">
  <span class="label">Tags to apply</span>
  <div class="tag-picks">
    {#each allTags as t (t.id)}
      <button type="button" class="pick" class:on={selectedSet.has(lc(t.name))} style={selectedSet.has(lc(t.name)) ? tagStyle(t) : ""} aria-pressed={selectedSet.has(lc(t.name))} on:click={() => toggle(t.name)}>
        {#if selectedSet.has(lc(t.name))}✓ {/if}{t.name}
      </button>
    {/each}
    {#each newNames as n (n)}
      <button type="button" class="pick on new" style={tagStyle({ name: n })} on:click={() => toggle(n)} title="New tag; created when you apply">✓ {n} <span class="new-badge">new</span></button>
    {/each}
    <input class="new-tag" type="text" bind:value={newTag} on:keydown={onNewTagKeydown} on:blur={addNewTag} placeholder="New tag…" maxlength="40" aria-label="New tag name" />
  </div>
</div>

<label class="remove-opt">
  <input type="checkbox" bind:checked={removeOthers} />
  <span>Also remove {selected.length === 1 ? "this tag" : "these tags"} from stations <strong>not</strong> in the list</span>
</label>

<div class="actions">
  <button type="button" on:click={() => run(true)} disabled={!canPreview}>{busy && !preview ? "Checking…" : "Preview"}</button>
  {#if error}<span class="error">{error}</span>{/if}
</div>

{#if preview}
  <div class="panel">
    <div class="summary">
      <strong>{plural(preview.recognized, "callsign")}</strong> recognized{#if preview.new_stations}, {plural(preview.new_stations, "new station")}{/if}.
      {#if preview.ignored.length}
        <details>
          <summary>{plural(preview.ignored.length, "entry", "entries")} skipped (not a callsign)</summary>
          <p class="calls">{preview.ignored.slice(0, 200).join(", ")}{#if preview.ignored.length > 200} …and {preview.ignored.length - 200} more{/if}</p>
        </details>
      {/if}
      <details>
        <summary>Show recognized callsigns</summary>
        <p class="calls">{preview.calls.join(", ")}</p>
      </details>
    </div>

    <ul class="tag-results">
      {#each preview.tags as t (t.name)}
        <li>
          <span class="chip" style={tagStyle(tagFor(t.name))}>{t.name}</span>
          {#if !t.exists}<span class="new-badge">new tag</span>{/if}
          <span class="add">+{t.add}</span> to add
          <span class="muted">· {t.already} already tagged</span>
          {#if removeOthers}
            {#if t.remove > 0}<span class="remove">· −{t.remove} to remove</span>{:else}<span class="muted">· none to remove</span>{/if}
          {/if}
          {#if t.remove > 0}
            <details class="remove-list">
              <summary>Will lose {t.name}: {plural(t.remove, "station")}</summary>
              <p class="calls">{t.remove_calls.join(", ")}</p>
            </details>
          {/if}
        </li>
      {/each}
    </ul>

    <div class="actions">
      <button type="button" class="apply" class:danger={totalRemove > 0} on:click={() => run(false)} disabled={busy || (totalAdd === 0 && totalRemove === 0)}>
        {busy ? "Applying…" : totalAdd === 0 && totalRemove === 0 ? "Nothing to change" : `Apply: +${totalAdd}${totalRemove ? ` / −${totalRemove}` : ""}`}
      </button>
      <button type="button" class="link" on:click={() => (preview = null)}>Cancel</button>
    </div>
  </div>
{/if}

{#if done}
  <p class="done">
    ✓ Done. {#each done.tags as t, i}{i ? "; " : ""}<strong>{t.name}</strong>: +{t.add}{#if t.remove} / −{t.remove}{/if}{/each}.
  </p>
{/if}

<style>
  .hint { color: var(--text-muted); font-size: 0.8rem; margin: 0 0 0.75rem; line-height: 1.4; }
  .hint code { font-size: 0.75rem; }
  .field { display: flex; flex-direction: column; gap: 0.3rem; margin-bottom: 0.75rem; }
  .label-row { display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; }
  label, .label { font-size: 0.8rem; color: var(--text-muted); }

  textarea, .new-tag {
    background: var(--bg-input); border: 1px solid var(--border-input); color: var(--text);
    padding: 0.4rem 0.5rem; font-family: inherit; font-size: 0.85rem; border-radius: 3px;
  }
  textarea { resize: vertical; min-height: 6rem; }
  textarea:focus, .new-tag:focus { outline: none; border-color: var(--accent); }

  .tag-picks { display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; }
  .pick {
    padding: 0.15rem 0.6rem; border-radius: 999px; border: 2px solid var(--border-input);
    background: transparent; color: var(--text-muted); font-family: inherit; font-size: 0.8rem; font-weight: bold; cursor: pointer;
  }
  .pick.on { border-color: transparent; }
  .pick:not(.on):hover { color: var(--text); background: var(--row-hover); }
  .new-tag { width: 8rem; padding: 0.2rem 0.5rem; font-size: 0.8rem; }
  .new-badge {
    font-size: 0.65rem; font-weight: bold; text-transform: uppercase; letter-spacing: 0.05em;
    padding: 0 0.3rem; border-radius: 3px; background: rgba(0, 0, 0, 0.25);
  }

  .remove-opt { display: flex; align-items: flex-start; gap: 0.4rem; line-height: 1.35; font-size: 0.85rem; color: var(--text); margin-bottom: 0.75rem; cursor: pointer; }

  .actions { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
  .error { color: var(--accent-error, #cc4444); font-size: 0.8rem; }
  .remove-opt input { margin: 0.15rem 0 0; flex-shrink: 0; }
  .link { background: none; border: none; padding: 0; font: inherit; font-size: 0.8rem; color: var(--accent); cursor: pointer; }
  .link:hover { text-decoration: underline; }

  .panel { margin-top: 0.75rem; padding: 0.6rem 0.75rem; border: 1px solid var(--border); border-radius: 4px; background: var(--bg-card); }
  .summary { font-size: 0.85rem; margin-bottom: 0.5rem; }
  details { margin-top: 0.3rem; font-size: 0.8rem; }
  summary { cursor: pointer; color: var(--text-muted); }
  .calls { margin: 0.3rem 0 0; font-size: 0.75rem; color: var(--text); max-height: 8rem; overflow-y: auto; overflow-wrap: anywhere; line-height: 1.5; }

  .tag-results { list-style: none; margin: 0 0 0.6rem; padding: 0; }
  .tag-results li { padding: 0.35rem 0; border-top: 1px solid var(--border); font-size: 0.85rem; }
  .chip { padding: 0.05rem 0.55rem; border-radius: 999px; font-size: 0.8rem; font-weight: bold; margin-right: 0.3rem; }
  .add { color: var(--accent); font-weight: bold; }
  .muted { color: var(--text-muted); }
  .remove { color: var(--accent-error, #cc4444); font-weight: bold; }
  .remove-list summary { color: var(--accent-error, #cc4444); }

  .apply.danger { background: var(--accent-delete, #cc3333); color: #fff; }
  .done { margin: 0.75rem 0 0; font-size: 0.85rem; color: var(--accent); }
</style>
