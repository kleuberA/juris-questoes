// Ilustrações vetoriais da marca (SVG inline). Cores seguem a paleta Estuda Leges.
const G = '#17a34a', GL = '#34d399';

const icon = {
  saude: () => `<rect x="-9" y="-27" width="18" height="54" rx="4" fill="#fff"/><rect x="-27" y="-9" width="54" height="18" rx="4" fill="#fff"/>`,
  previdencia: () => [14, 0, -14].map((y) => `<ellipse cx="0" cy="${y}" rx="26" ry="10" fill="#fff" stroke="${G}" stroke-width="3"/>`).join(''),
  assistencia: () => `<path d="M0 24 C-38 -2 -30 -28 -13 -28 C-5 -28 0 -21 0 -17 C0 -21 5 -28 13 -28 C30 -28 38 -2 0 24 Z" fill="#fff"/>`,
  trabalhador: () => `<circle cx="0" cy="-18" r="14" fill="#fff"/><path d="M-28 28 Q-28 -2 0 -2 Q28 -2 28 28 Z" fill="#fff"/><path d="M-16 -26 Q0 -44 16 -26 Z" fill="#fff"/>`,
  empregador: () => `<rect x="-32" y="-12" width="64" height="42" rx="7" fill="#fff"/><path d="M-13 -12 v-9 h26 v9" fill="none" stroke="#fff" stroke-width="6"/><rect x="-32" y="6" width="64" height="5" fill="${G}"/>`,
  aposentado: () => `<circle cx="-6" cy="-18" r="14" fill="#fff"/><path d="M-34 28 Q-34 -2 -6 -2 Q22 -2 22 28 Z" fill="#fff"/><path d="M34 -6 V30" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M34 -6 q0 -12 -12 -10" fill="none" stroke="#fff" stroke-width="6" stroke-linecap="round"/>`,
  governo: () => `<path d="M-36 -8 L0 -32 L36 -8 Z" fill="#fff"/>` + [-24, -8, 8, 24].map((x) => `<rect x="${x - 5}" y="-3" width="10" height="30" fill="#fff"/>`).join('') + `<rect x="-38" y="29" width="76" height="8" rx="3" fill="#fff"/>`,
};

// disco com ícone, centrado em (cx, cy)
const disc = (name, cx, cy, r = 64, ring = GL) =>
  `<g transform="translate(${cx} ${cy})"><circle r="${r}" fill="${G}" stroke="${ring}" stroke-width="6"/><g transform="scale(${r / 64})">${icon[name]()}</g></g>`;

// banquinho de três pernas = o "tripé" da seguridade social
const tripe = (txt = '#eaf3ee', leg = '#1f6b45', ring = GL) => `
<svg viewBox="0 0 840 640" xmlns="http://www.w3.org/2000/svg" font-family="Inter, sans-serif">
  <g stroke="${leg}" stroke-width="30" stroke-linecap="round">
    <line x1="200" y1="100" x2="140" y2="430"/><line x1="420" y1="110" x2="420" y2="430"/><line x1="640" y1="100" x2="700" y2="430"/>
  </g>
  <rect x="100" y="30" width="640" height="84" rx="42" fill="${G}"/>
  <text x="420" y="84" text-anchor="middle" font-size="33" font-weight="700" letter-spacing="3" fill="#fff">SEGURIDADE SOCIAL</text>
  ${disc('saude', 140, 480, 64, ring)}${disc('previdencia', 420, 480, 64, ring)}${disc('assistencia', 700, 480, 64, ring)}
  <g font-size="36" font-weight="700" fill="${txt}" text-anchor="middle">
    <text x="140" y="610">Saúde</text><text x="420" y="610">Previdência</text><text x="700" y="610">Assistência</text></g>
</svg>`;

// quatro participantes da gestão quadripartite (art. 194, VII)
const quadri = (txt = '#14231c', ring = '#d9efe1') => `
<svg viewBox="0 0 840 560" xmlns="http://www.w3.org/2000/svg" font-family="Inter, sans-serif">
  ${disc('trabalhador', 210, 100, 76, ring)}${disc('empregador', 630, 100, 76, ring)}${disc('aposentado', 210, 370, 76, ring)}${disc('governo', 630, 370, 76, ring)}
  <g font-size="38" font-weight="700" fill="${txt}" text-anchor="middle">
    <text x="210" y="232">Trabalhadores</text><text x="630" y="232">Empregadores</text><text x="210" y="502">Aposentados</text><text x="630" y="502">Governo</text></g>
</svg>`;

// de onde vem o dinheiro (art. 195)
const financia = () => `
<svg viewBox="0 0 840 520" xmlns="http://www.w3.org/2000/svg" font-family="Inter, sans-serif">
  <defs><marker id="a" markerUnits="userSpaceOnUse" markerWidth="24" markerHeight="24" refX="20" refY="12" orient="auto"><path d="M0 0 L24 12 L0 24 Z" fill="${GL}"/></marker></defs>
  <rect x="0" y="40" width="400" height="170" rx="26" fill="#12221b" stroke="#1f6b45" stroke-width="3"/>
  <text x="200" y="108" text-anchor="middle" font-size="38" font-weight="700" fill="#eaf3ee">Orçamentos</text>
  <text x="200" y="152" text-anchor="middle" font-size="27" fill="#8fa89b">União, Estados,</text><text x="200" y="186" text-anchor="middle" font-size="27" fill="#8fa89b">DF e Municípios</text>
  <rect x="0" y="310" width="400" height="170" rx="26" fill="#12221b" stroke="#1f6b45" stroke-width="3"/>
  <text x="200" y="378" text-anchor="middle" font-size="38" font-weight="700" fill="#eaf3ee">Contribuições</text>
  <text x="200" y="428" text-anchor="middle" font-size="26" fill="#8fa89b">sociais</text>
  <path d="M410 125 C490 125 490 215 548 215" fill="none" stroke="${GL}" stroke-width="7" marker-end="url(#a)"/>
  <path d="M410 395 C490 395 490 305 548 305" fill="none" stroke="${GL}" stroke-width="7" marker-end="url(#a)"/>
  <circle cx="685" cy="260" r="140" fill="${G}"/>
  <text x="685" y="248" text-anchor="middle" font-size="38" font-weight="700" fill="#fff">Seguridade</text>
  <text x="685" y="298" text-anchor="middle" font-size="38" font-weight="700" fill="#fff">Social</text>
</svg>`;

module.exports = { icon, disc, tripe, quadri, financia };
