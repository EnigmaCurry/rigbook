<script>
  // Per-tag color overrides. Tags without an override get a color derived
  // from their name (see tagColors.js). Uses the same vanilla-colorful
  // picker as the theme and map colors; one tag's picker is open at a time.
  import { onMount, onDestroy } from "svelte";
  import "vanilla-colorful/hex-color-picker.js";
  import { defaultTagColor, tagColor, tagStyle } from "./tagColors.js";

  let tags = [];
  let loaded = false;
  let error = "";
  let openId = null;
  let hexInput = "";
  let saveTimer;

  const HEX = /^#[0-9a-f]{6}$/i;

  async function load() {
    try {
      const res = await fetch("/api/tags");
      if (res.ok) tags = await res.json();
    } catch {}
    loaded = true;
  }

  async function saveColor(id, color) {
    error = "";
    try {
      const res = await fetch(`/api/tags/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ color }),
      });
      const data = await res.json();
      if (!res.ok) { error = data.detail || "Could not save color"; return; }
      tags = tags.map(t => (t.id === id ? data : t));
      if (openId === id) hexInput = tagColor(data);
    } catch {
      error = "Could not save color";
    }
  }

  // Preview immediately; save once the color stops changing.
  function setColor(id, color) {
    tags = tags.map(t => (t.id === id ? { ...t, color } : t));
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => saveColor(id, color), 300);
  }

  function toggle(tag) {
    clearTimeout(saveTimer);
    if (openId === tag.id) { openId = null; return; }
    openId = tag.id;
    hexInput = tagColor(tag);
  }

  function onHexInput(tag) {
    if (HEX.test(hexInput)) setColor(tag.id, hexInput.toLowerCase());
  }

  function onHexBlur(tag) {
    if (!HEX.test(hexInput)) hexInput = tagColor(tags.find(t => t.id === tag.id) || tag);
  }

  function reset(tag) {
    clearTimeout(saveTimer);
    saveColor(tag.id, "");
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
  onDestroy(() => clearTimeout(saveTimer));
</script>

<p class="hint">Each tag gets a color from its name. Click a swatch to override it.</p>

{#if error}<p class="error">{error}</p>{/if}

{#if loaded && tags.length === 0}
  <p class="hint">No tags yet. Create them in Features &gt; Station Tags or from the QSO form.</p>
{:else}
  <ul class="color-list">
    {#each tags as tag (tag.id)}
      <li>
        <div class="row">
          <span class="chip" style={tagStyle(tag)}>{#if tag.priority}★ {/if}{tag.name}</span>
          <button
            type="button"
            class="swatch"
            class:active={openId === tag.id}
            style="background: {tagColor(tag)}"
            on:click={() => toggle(tag)}
            aria-expanded={openId === tag.id}
            aria-label="Change color for {tag.name}"
            title="Change color"
          ></button>
          {#if tag.color}
            <button type="button" class="btn-reset" on:click={() => reset(tag)} title="Back to the automatic color ({defaultTagColor(tag.name)})">Reset</button>
          {:else}
            <span class="auto">Auto</span>
          {/if}
        </div>
        {#if openId === tag.id}
          <div class="picker-wrap">
            <hex-color-picker use:picker={{ getValue: () => tagColor(tag), setValue: v => { hexInput = v; setColor(tag.id, v); } }}></hex-color-picker>
            <input
              type="text"
              class="hex"
              bind:value={hexInput}
              on:input={() => onHexInput(tag)}
              on:blur={() => onHexBlur(tag)}
              maxlength="7"
              aria-label="Hex color for {tag.name}"
            />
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

  .color-list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .color-list li {
    padding: 0.3rem 0;
    border-top: 1px solid var(--border);
  }
  .row {
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }

  .chip {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 0.1rem 0.55rem;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: bold;
    border: 1px solid transparent;
  }

  .swatch {
    margin-left: auto;
    width: 1.8rem;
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

  .btn-reset {
    font-size: 0.75rem;
    padding: 0.15rem 0.5rem;
    min-width: 3.5rem;
  }
  .auto {
    font-size: 0.75rem;
    color: var(--text-dim);
    min-width: 3.5rem;
    text-align: center;
  }

  .picker-wrap {
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 0.4rem;
    padding: 0.5rem 0 0.25rem;
  }
  .picker-wrap hex-color-picker {
    width: 140px;
    height: 140px;
    touch-action: none;
  }
  .hex {
    width: 5.5rem;
    text-align: center;
    font-size: 0.8rem;
    background: var(--bg-input);
    border: 1px solid var(--border-input);
    color: var(--text);
    padding: 0.25rem 0.4rem;
    font-family: inherit;
    border-radius: 3px;
  }
  .hex:focus {
    outline: none;
    border-color: var(--accent);
  }
</style>
