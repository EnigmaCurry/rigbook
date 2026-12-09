<script>
  // Callsign on a Hunting card: the callsign opens the station page, and the
  // "+" button starts a QSO from the spot (hidden once worked today).
  // Color/size come from the parent's wrapper class.
  import { createEventDispatcher } from "svelte";
  import { setZoomOrigin } from "./zoomOrigin.js";

  export let call = "";
  export let worked = false;

  const dispatch = createEventDispatcher();

  $: upper = (call || "").toUpperCase();
</script>

<span class="card-call">
  <a
    class="call-link"
    href="#/station/{encodeURIComponent(upper)}"
    on:click|preventDefault={e => { setZoomOrigin(e.currentTarget.closest(".card") || e.currentTarget); dispatch("open", upper); }}
    title={worked ? `Already worked today. Open station page for ${upper}` : `Open station page for ${upper}`}
  >{call}<slot /></a>
  {#if !worked}
    <button type="button" class="add-qso" on:click={() => dispatch("add")} title="Add QSO with {upper}" aria-label="Add QSO with {upper}">+</button>
  {/if}
</span>

<style>
  .card-call {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    min-width: 0;
  }

  .call-link {
    color: inherit;
    font: inherit;
    text-decoration: none;
    white-space: nowrap;
  }
  .call-link:hover,
  .call-link:focus-visible {
    text-decoration: underline;
    outline: none;
  }

  .add-qso {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.15rem;
    height: 1.15rem;
    padding: 0;
    border: 1px solid var(--accent);
    border-radius: 3px;
    background: transparent;
    color: var(--accent);
    font-size: 0.85rem;
    font-weight: bold;
    line-height: 1;
    cursor: pointer;
    flex-shrink: 0;
  }
  .add-qso:hover,
  .add-qso:focus-visible {
    background: var(--accent);
    color: var(--accent-text);
    outline: none;
  }
</style>
