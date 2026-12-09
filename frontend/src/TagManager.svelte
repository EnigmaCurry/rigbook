<script>
  // Create, rename, recolor and delete station tags; see who carries each.
  // Colors default to one derived from the name (tagColors.js); a swatch
  // opens a picker to override it.
  import { onMount, onDestroy, createEventDispatcher } from "svelte";
  import "vanilla-colorful/hex-color-picker.js";
  import { defaultTagColor, tagColor, tagStyle } from "./tagColors.js";

  let tags = [];
  let loaded = false;
  let error = "";
  let newName = "";
  let editingId = null;
  let editName = "";
  let confirmDeleteId = null;
  let expandedId = null; // member list
  let members = [];
  let colorId = null; // open color picker
  let hexInput = "";
  let colorTimer;

  const HEX = /^#[0-9a-f]{6}$/i;
  const dispatch = createEventDispatcher();

  /** Reload the tag list (e.g. after a bulk change elsewhere). */
  export async function load() {
    try {
      const res = await fetch("/api/tags");
      if (res.ok) tags = await res.json();
    } catch {}
    loaded = true;
  }

  async function createTag() {
    const name = newName.trim();
    if (!name) return;
    error = "";
    const res = await fetch("/api/tags", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const data = await res.json();
    if (!res.ok) { error = data.detail || "Could not create tag"; return; }
    newName = "";
    await load();
    dispatch("changed");
  }

  async function patchTag(id, body) {
    error = "";
    try {
      const res = await fetch(`/api/tags/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await res.json();
      if (!res.ok) { error = data.detail || "Could not update tag"; return null; }
      tags = tags.map(t => (t.id === id ? data : t));
      if (body.name !== undefined) dispatch("changed");
      return data;
    } catch {
      error = "Could not update tag";
      return null;
    }
  }

  // --- Rename ---
  function startRename(tag) {
    editingId = tag.id;
    editName = tag.name;
  }

  async function commitRename(tag) {
    const name = editName.trim();
    if (name && name !== tag.name) {
      if (!(await patchTag(tag.id, { name }))) return;
    }
    editingId = null;
  }

  function onRenameKeydown(e, tag) {
    if (e.key === "Enter") { e.preventDefault(); commitRename(tag); }
    else if (e.key === "Escape") { editingId = null; }
  }

  // --- Delete ---
  async function deleteTag(tag) {
    if (confirmDeleteId !== tag.id) { confirmDeleteId = tag.id; return; }
    confirmDeleteId = null;
    error = "";
    const res = await fetch(`/api/tags/${tag.id}`, { method: "DELETE" });
    if (!res.ok) { error = "Could not delete tag"; return; }
    if (expandedId === tag.id) expandedId = null;
    if (colorId === tag.id) colorId = null;
    await load();
    dispatch("changed");
  }

  // --- Members ---
  async function toggleMembers(tag) {
    if (expandedId === tag.id) { expandedId = null; return; }
    expandedId = tag.id;
    members = [];
    try {
      const res = await fetch(`/api/stations?tag=${encodeURIComponent(tag.name)}`);
      if (res.ok) members = await res.json();
    } catch {}
  }

  // --- Color ---
  function toggleColor(tag) {
    clearTimeout(colorTimer);
    if (colorId === tag.id) { colorId = null; return; }
    colorId = tag.id;
    hexInput = tagColor(tag);
  }

  // Preview immediately; save once the color stops changing.
  function setColor(id, color) {
    tags = tags.map(t => (t.id === id ? { ...t, color } : t));
    clearTimeout(colorTimer);
    colorTimer = setTimeout(() => patchTag(id, { color }), 300);
  }

  function onHexInput(tag) {
    if (HEX.test(hexInput)) setColor(tag.id, hexInput.toLowerCase());
  }

  function onHexBlur(tag) {
    if (!HEX.test(hexInput)) hexInput = tagColor(tags.find(t => t.id === tag.id) || tag);
  }

  async function resetColor(tag) {
    clearTimeout(colorTimer);
    const data = await patchTag(tag.id, { color: "" });
    if (data && colorId === tag.id) hexInput = tagColor(data);
  }

  function picker(node, { getValue, setValue }) {
    node.setAttribute("color", getValue());
    const onChange = e => setValue(e.detail.value);
    node.addEventListener("color-changed", onChange);
    return {
      update({ getValue }) { node.setAttribute("color", getValue()); },
      destroy() { node.removeEventListener("color-changed", onChange); },
    };
  }

  onMount(load);
  onDestroy(() => clearTimeout(colorTimer));
</script>

<p class="hint">
  Tags belong to a callsign, not a single QSO. Add them from the QSO form.
  On the Hunting page, click a tag to give it its own section of live spots.
</p>

<form class="add-row" on:submit|preventDefault={createTag}>
  <input type="text" bind:value={newName} placeholder="New tag (e.g. LICW)" maxlength="40" autocomplete="off" aria-label="New tag name" />
  <button type="submit" disabled={!newName.trim()}>Add</button>
</form>

{#if error}<p class="error">{error}</p>{/if}

{#if loaded && tags.length === 0}
  <p class="hint">No tags yet.</p>
{:else if tags.length}
  <ul class="tag-list">
    {#each tags as tag (tag.id)}
      <li>
        <div class="tag-row">
          <button
            type="button"
            class="swatch"
            class:active={colorId === tag.id}
            style="background: {tagColor(tag)}"
            on:click={() => toggleColor(tag)}
            aria-expanded={colorId === tag.id}
            aria-label="Change color for {tag.name}"
            title={tag.color ? "Custom color: click to change" : "Automatic color: click to change"}
          ></button>
          {#if editingId === tag.id}
            <!-- svelte-ignore a11y-autofocus -->
            <input class="rename" type="text" bind:value={editName} maxlength="40" autofocus on:keydown={e => onRenameKeydown(e, tag)} on:blur={() => commitRename(tag)} aria-label="Rename tag {tag.name}" />
          {:else}
            <button type="button" class="link name" on:click={() => startRename(tag)} title="Rename"><span class="chip" style={tagStyle(tag)}>{tag.name}</span></button>
          {/if}
          <button type="button" class="link count" on:click={() => toggleMembers(tag)} aria-expanded={expandedId === tag.id}>
            {tag.count} station{tag.count === 1 ? "" : "s"}
          </button>
          <button type="button" class="btn-delete" class:confirm={confirmDeleteId === tag.id} on:click={() => deleteTag(tag)} on:blur={() => { if (confirmDeleteId === tag.id) confirmDeleteId = null; }}>
            {confirmDeleteId === tag.id ? "Really delete?" : "Delete"}
          </button>
        </div>
        {#if colorId === tag.id}
          <div class="color-panel">
            <hex-color-picker use:picker={{ getValue: () => tagColor(tag), setValue: v => { hexInput = v; setColor(tag.id, v); } }}></hex-color-picker>
            <div class="color-controls">
              <input
                type="text"
                class="hex"
                bind:value={hexInput}
                on:input={() => onHexInput(tag)}
                on:blur={() => onHexBlur(tag)}
                maxlength="7"
                aria-label="Hex color for {tag.name}"
              />
              {#if tag.color}
                <button type="button" class="btn-small" on:click={() => resetColor(tag)} title="Back to the automatic color ({defaultTagColor(tag.name)})">Reset to auto</button>
              {:else}
                <span class="auto">Automatic</span>
              {/if}
            </div>
          </div>
        {/if}
        {#if expandedId === tag.id}
          <div class="members">
            {#if members.length === 0}
              <span class="hint">No stations.</span>
            {:else}
              {#each members as m}<a href="#/station/{encodeURIComponent(m.call)}" title={m.notes || `Open station page for ${m.call}`}>{m.call}</a>{/each}
            {/if}
          </div>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<style>
  .hint {
    color: var(--text-muted);
    font-size: 0.8rem;
    margin: 0 0 0.5rem;
  }
  .error {
    color: var(--accent-error, #cc4444);
    font-size: 0.8rem;
    margin: 0 0 0.5rem;
  }

  input[type="text"] {
    background: var(--bg-input);
    border: 1px solid var(--border-input);
    color: var(--text);
    padding: 0.3rem 0.5rem;
    font-family: inherit;
    font-size: 0.9rem;
    border-radius: 3px;
  }
  input[type="text"]:focus {
    outline: none;
    border-color: var(--accent);
  }

  .add-row {
    display: flex;
    gap: 0.5rem;
    align-items: center;
    margin-bottom: 0.75rem;
    flex-wrap: wrap;
  }
  .add-row input[type="text"] {
    flex: 1;
    min-width: 9rem;
  }

  .tag-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .tag-list li {
    border-top: 1px solid var(--border);
    padding: 0.35rem 0;
  }

  .tag-row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }

  .swatch {
    width: 1.4rem;
    height: 1.4rem;
    padding: 0;
    border: 2px solid var(--border-input);
    border-radius: 3px;
    cursor: pointer;
    flex-shrink: 0;
  }
  .swatch.active,
  .swatch:focus-visible {
    border-color: var(--accent);
    outline: none;
  }

  .link {
    background: none;
    border: none;
    padding: 0;
    font: inherit;
    cursor: pointer;
    color: var(--text);
    text-align: left;
  }
  .link:hover,
  .link:focus-visible {
    text-decoration: underline;
    outline: none;
  }
  .name {
    font-weight: bold;
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .chip {
    display: inline-block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    vertical-align: middle;
    padding: 0.05rem 0.55rem;
    border-radius: 999px;
    font-size: 0.8rem;
    border: 1px solid transparent;
  }
  .rename {
    flex: 1;
    min-width: 0;
  }
  .count {
    color: var(--text-muted);
    font-size: 0.8rem;
    white-space: nowrap;
  }

  .btn-delete {
    font-size: 0.75rem;
    padding: 0.15rem 0.5rem;
  }
  .btn-delete.confirm {
    background: var(--accent-delete, #cc4444);
    color: #fff;
  }

  .color-panel {
    display: flex;
    align-items: flex-start;
    gap: 0.75rem;
    padding: 0.5rem 0 0.25rem 2rem;
    flex-wrap: wrap;
  }
  .color-panel hex-color-picker {
    width: 140px;
    height: 140px;
    touch-action: none;
  }
  .color-controls {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    align-items: flex-start;
  }
  .hex {
    width: 5.5rem;
    text-align: center;
    font-size: 0.8rem !important;
  }
  .btn-small {
    font-size: 0.75rem;
    padding: 0.15rem 0.5rem;
  }
  .auto {
    font-size: 0.75rem;
    color: var(--text-dim);
  }

  .members {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem 0.75rem;
    padding: 0.35rem 0 0.1rem 2rem;
    font-size: 0.85rem;
  }
  .members a {
    color: var(--accent-callsign, var(--accent));
    text-decoration: none;
    font-weight: bold;
  }
  .members a:hover {
    text-decoration: underline;
  }
</style>
