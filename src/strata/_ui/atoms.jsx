// ─────────────────────────────────────────────────────────────────────
// Strata · small shared atoms: the icon and the toast. Components are in ds.jsx.
// ─────────────────────────────────────────────────────────────────────

const ICON_SVG_CACHE = new Map();

function lucideKey(name) {
  return name
    .split("-")
    .map((p) => p.charAt(0).toUpperCase() + p.slice(1))
    .join("");
}

function getIconSvg(name, size) {
  const cacheKey = `${name}@${size}`;
  const cached = ICON_SVG_CACHE.get(cacheKey);
  if (cached !== undefined) return cached;
  const lib = window.lucide;
  const iconNode = lib && lib.icons && lib.icons[lucideKey(name)];
  if (!iconNode || !lib.createElement) {
    ICON_SVG_CACHE.set(cacheKey, null);
    return null;
  }
  const svg = lib.createElement(iconNode, { width: size, height: size });
  const html = svg.outerHTML;
  ICON_SVG_CACHE.set(cacheKey, html);
  return html;
}

function Icon({ name, size = 16, style = {}, className = "" }) {
  const html = getIconSvg(name, size);
  const spanStyle = { width: size, height: size, display: "inline-flex", flexShrink: 0, ...style };
  if (!html) {
    return <span className={className} style={spanStyle} aria-hidden="true" />;
  }
  return (
    <span
      className={className}
      style={spanStyle}
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}

function Toast({ text, onDone }) {
  React.useEffect(() => {
    const id = setTimeout(onDone, 2400);
    return () => clearTimeout(id);
  }, [text, onDone]);
  return (
    <div className="strata-toast">
      <Icon name="check" size={14} />
      {text}
    </div>
  );
}

Object.assign(window, { Icon, Toast });
