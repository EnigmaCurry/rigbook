<script>
  // Create, rename, prioritize and delete station tags; see who carries each.
  import { onMount } from "svelte";
  import { tagStyle } from "./tagColors.js";

  let tags = [];
  let loaded = false;
  let error = "";
  let newName = "";
  let newPriority = true;
  let editingId = null;
  let editName = "";
  let confirmDeleteId = null;
  let expandedId = null;
  let members = [];

  async function load() {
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
      body: JSON.stringify({ name, priority: newPriority }),
    });
    const data = await res.json();
    if (!res.ok) { error = data.detail || "Could not create tag"; return; }
    newName = "";
    await load();
  }

  async function patchTag(tag, body) {
    error = "";
    const res = await fetch(`/api/tags/${tag.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (!res.ok) { error = data.detail || "Could not update tag"; return false; }
    tags = tags.map(t => (t.id === tag.id ? data : t));
    return true;
  }

  function startRename(tag) {
    editingId = tag.id;
    editName = tag.name;
  }

  async function commitRename(tag) {
    const name = editName.trim();
    if (name && name !== tag.name) {
      if (!(await patchTag(tag, { name }))) return;
    }
    editingId = null;
  }

  function onRenameKeydown(e, tag) {
    if (e.key === "Enter") { e.preventDefault(); commitRename(tag); }
    else if (e.key === "Escape") { editingId = null; }
  }

  async function deleteTag(tag) {
    if (confirmDeleteId !== tag.id) { confirmDeleteId = tag.id; return; }
    confirmDeleteId = null;
    error = "";
    const res = await fetch(`/api/tags/${tag.id}`, { method: "DELETE" });
    if (!res.ok) { error = "Could not delete tag"; return; }
    if (expandedId === tag.id) expandedId = null;
    await load();
  }

  async function toggleMembers(tag) {
    if (expandedId === tag.id) { expandedId = null; return; }
    expandedId = tag.id;
    members = [];
    try {
      const res = await fetch(`/api/stations?tag=${encodeURIComponent(tag.name)}`);
      if (res.ok) members = await res.json();
    } catch {}
  }

  onMount(load);
</script>

<p class="hint">
  Tags belong to a callsign, not a single QSO. Add them from the QSO form.
  Stations with a <strong>★ priority</strong> tag appear in the Priority section at the top of the Hunting page.
</p>

<form class="add-row" on:submit|preventDefault={createTag}>
  <input type="text" bind:value={newName} placeholder="New tag (e.g. LICW)" maxlength="40" autocomplete="off" aria-label="New tag name" />
  <label class="inline"><input type="checkbox" bind:checked={newPriority} /> Priority</label>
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
          <label class="inline prio" title="Show these stations in the Hunting Priority section">
            <input type="checkbox" checked={tag.priority} on:change={e => patchTag(tag, { priority: e.target.checked })} />
            ★
          </label>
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

  .inline {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    font-size: 0.85rem;
    color: var(--text);
    cursor: pointer;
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

  .prio {
    color: var(--accent);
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

  .members {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem 0.75rem;
    padding: 0.35rem 0 0.1rem 1.6rem;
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
