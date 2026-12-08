// Tag chip colors: derived deterministically from the tag name, unless the
// tag has a "#rrggbb" override (set in Settings > Appearance > Tag Colors).

// Distinct mid-tone hues that read on both dark and light themes.
export const TAG_PALETTE = [
  "#e05d5d", // red
  "#e8873a", // orange
  "#d9b021", // gold
  "#8fbf3a", // lime
  "#3fae6a", // green
  "#2bb3a3", // teal
  "#35a3d9", // sky
  "#4f7fe0", // blue
  "#7b68d9", // indigo
  "#a865d1", // violet
  "#d45fae", // magenta
  "#9a8a78", // taupe
];

// FNV-1a: small, stable string hash. Lowercased because tag names are
// case-insensitive, so "licw" and "LICW" must get the same color.
function hash(str) {
  let h = 0x811c9dc5;
  for (const ch of str.toLowerCase()) {
    h ^= ch.codePointAt(0);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h;
}

export function defaultTagColor(name) {
  return TAG_PALETTE[hash(name || "") % TAG_PALETTE.length];
}

/** Background color for a tag ({name, color} object or a bare name). */
export function tagColor(tag) {
  if (tag && typeof tag === "object") return tag.color || defaultTagColor(tag.name);
  return defaultTagColor(tag);
}

/** Black or white text, whichever contrasts better with the background. */
export function tagTextColor(bg) {
  const m = /^#([0-9a-f]{6})$/i.exec(bg || "");
  if (!m) return "#fff";
  const n = parseInt(m[1], 16);
  const lin = c => {
    c /= 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  const L = 0.2126 * lin((n >> 16) & 255) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255);
  // Contrast vs white = 1.05/(L+0.05); vs black = (L+0.05)/0.05
  return (L + 0.05) / 0.05 > 1.05 / (L + 0.05) ? "#000" : "#fff";
}

/** Inline style string for a tag chip. */
export function tagStyle(tag) {
  const bg = tagColor(tag);
  return `background: ${bg}; color: ${tagTextColor(bg)}; border-color: ${bg};`;
}
