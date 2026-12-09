<script>
  // Tag chips on the Hunting page: click to show/hide a tag's section,
  // drag (mouse or touch) or Alt+Arrow to reorder sections.
  import { createEventDispatcher, onDestroy } from "svelte";
  import { tagColor, tagStyle } from "./tagColors.js";

  /** All tags in section order: [{id, name, color}, ...] */
  export let tags = [];
  export let enabledIds = new Set();
  /** Live spot count per tag id */
  export let counts = {};
  export let potaEnabled = false;
  export let deprioritizePota = false;
  /** Spots in enabled sections whose station is activating on POTA */
  export let activatorCount = 0;

  const dispatch = createEventDispatcher();

  // Pointer drag state. `order` is the working order while dragging.
  //
  // Move/up are tracked on the window, not the chip: the chips are re-ordered
  // in the DOM while dragging, and moving the dragged chip drops any pointer
  // capture on it. With chip-level handlers, releasing anywhere but over a
  // chip was missed and the new order was never committed.
  let drag = null; // { id, pointerId, x, y, moved }
  let order = null;
  let suppressClick = false;

  $: byId = Object.fromEntries(tags.map(t => [t.id, t]));
  $: shown = order ? order.map(id => byId[id]).filter(Boolean) : tags;

  function onPointerDown(e, tag) {
    if (e.button !== 0 || drag) return;
    drag = { id: tag.id, pointerId: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerCancel);
    window.addEventListener("blur", onPointerUp);
  }

  function stopListening() {
    window.removeEventListener("pointermove", onPointerMove);
    window.removeEventListener("pointerup", onPointerUp);
    window.removeEventListener("pointercancel", onPointerCancel);
    window.removeEventListener("blur", onPointerUp);
  }

  function onPointerMove(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    // Button released somewhere we didn't hear about (e.g. outside the window)
    if (e.pointerType === "mouse" && e.buttons === 0) { onPointerUp(); return; }
    if (!drag.moved) {
      if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
      drag.moved = true;
      order = tags.map(t => t.id);
    }
    const el = document.elementFromPoint(e.clientX, e.clientY)?.closest("[data-tag-id]");
    if (!el) return;
    const overId = Number(el.dataset.tagId);
    if (overId === drag.id) return;
    const r = el.getBoundingClientRect();
    const after = e.clientX > r.left + r.width / 2;
    const ids = order.filter(id => id !== drag.id);
    let i = ids.indexOf(overId);
    if (i < 0) return;
    if (after) i++;
    ids.splice(i, 0, drag.id);
    if (ids.join() !== order.join()) order = ids;
  }

  // End of drag: commit the order wherever the pointer was released.
  function onPointerUp(e) {
    if (!drag || (e?.pointerId !== undefined && e.pointerId !== drag.pointerId)) return;
    const moved = drag.moved;
    drag = null;
    stopListening();
    if (moved) {
      // Swallow the click that may follow this pointerup on a chip, but only
      // that one: clear on the next tick so a later real click still works.
      suppressClick = true;
      setTimeout(() => { suppressClick = false; }, 0);
      if (order && order.join() !== tags.map(t => t.id).join()) dispatch("reorder", order);
    }
    order = null;
  }

  // Browser took over the gesture: abandon the drag, keep the old order.
  function onPointerCancel(e) {
    if (!drag || e.pointerId !== drag.pointerId) return;
    drag = null;
    order = null;
    stopListening();
  }

  onDestroy(stopListening);

  function onClick(tag) {
    if (suppressClick) { suppressClick = false; return; }
    dispatch("toggle", tag.id);
  }

  function onKeydown(e, tag) {
    if (!e.altKey || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
    e.preventDefault();
    const ids = tags.map(t => t.id);
    const i = ids.indexOf(tag.id);
    const j = e.key === "ArrowLeft" ? i - 1 : i + 1;
    if (j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    dispatch("reorder", ids);
    // Keep focus on the moved chip after re-render
    const target = e.currentTarget;
    requestAnimationFrame(() => target.parentElement?.querySelector(`[data-tag-id="${tag.id}"]`)?.focus());
  }
</script>

{#if tags.length}
  <div class="tag-row">
    <a class="row-label" href="#/settings/tags" title="Manage tags in Settings. Click a tag chip to show its section; drag (or Alt+←/→) to reorder.">Tags</a>
    <div class="chips" class:dragging={drag?.moved}>
      {#each shown as tag (tag.id)}
        <button
          type="button"
          class="tag-chip"
          class:on={enabledIds.has(tag.id)}
          class:lifted={drag?.moved && drag.id === tag.id}
          style={enabledIds.has(tag.id) ? tagStyle(tag) : `border-color: ${tagColor(tag)};`}
          data-tag-id={tag.id}
          aria-pressed={enabledIds.has(tag.id)}
          title="{enabledIds.has(tag.id) ? 'Showing' : 'Hidden'}: {tag.name} ({counts[tag.id] || 0} live) · click to {enabledIds.has(tag.id) ? 'hide' : 'show'}, drag to reorder"
          on:click={() => onClick(tag)}
          on:keydown={e => onKeydown(e, tag)}
          on:pointerdown={e => onPointerDown(e, tag)}
        >
          {#if enabledIds.has(tag.id)}<span class="check" aria-hidden="true">✓</span>{/if}{tag.name}<span class="count" class:zero={!counts[tag.id]}>{counts[tag.id] || 0}</span>
        </button>
      {/each}
    </div>
    {#if potaEnabled}
      <label class="pota-toggle" title="Tagged stations who are activating a park show only in the POTA list, not in their tag sections. {activatorCount} spot{activatorCount === 1 ? '' : 's'} in your enabled sections {deprioritizePota ? (activatorCount === 1 ? 'is' : 'are') + ' hidden' : 'would be hidden'}.">
        <input type="checkbox" checked={deprioritizePota} on:change={e => dispatch("deprioritize", e.target.checked)} />
        Activators only in POTA
        <span class="count" class:zero={!activatorCount}>{deprioritizePota ? `${activatorCount} hidden` : activatorCount}</span>
      </label>
    {/if}
  </div>
{/if}

<style>
  .tag-row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
    margin: -0.5rem 0 0.75rem;
  }

  .row-label {
    font-size: 0.8rem;
    color: var(--text-muted);
    text-decoration: none;
  }
  .row-label:hover,
  .row-label:focus-visible {
    color: var(--accent);
    text-decoration: underline;
    outline: none;
  }

  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
    flex: 1;
    min-width: 0;
  }

  .tag-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    padding: 0.15rem 0.6rem;
    border-radius: 999px;
    /* Off: outline in the tag's color (set inline), no fill, muted text.
       On: filled with the tag's color (set inline) plus a check mark. */
    border: 2px solid var(--border-input);
    background: transparent;
    color: var(--text-muted);
    font-family: inherit;
    font-size: 0.8rem;
    font-weight: bold;
    cursor: pointer;
    user-select: none;
    touch-action: none; /* let pointer events drive dragging on touch screens */
    transition: transform 0.1s, background 0.15s;
  }
  .tag-chip:not(.on):hover {
    color: var(--text);
    background: var(--row-hover, rgba(127, 127, 127, 0.15));
  }
  .check {
    margin-right: -0.1rem;
  }
  .tag-chip:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  .chips.dragging .tag-chip {
    cursor: grabbing;
  }
  .tag-chip.lifted {
    transform: scale(1.08);
    box-shadow: 0 3px 10px rgba(0, 0, 0, 0.4);
  }

  .count {
    font-size: 0.7rem;
    padding: 0 0.3rem;
    border-radius: 999px;
    background: rgba(0, 0, 0, 0.25);
  }
  .tag-chip:not(.on) .count {
    background: rgba(127, 127, 127, 0.2);
  }
  .count.zero {
    opacity: 0.6;
  }

  .pota-toggle .count {
    background: rgba(127, 127, 127, 0.2);
  }
  .pota-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    font-size: 0.8rem;
    color: var(--text);
    cursor: pointer;
    white-space: nowrap;
  }
</style>
