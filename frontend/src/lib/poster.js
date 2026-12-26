// Draws a warning as a 1080 by 1350 picture, the size that fills a phone screen in most apps.
export const SIZE = { width: 1080, height: 1350 };
const M = 72;
const FONT = '"Anek Tamil Variable", "Nirmala UI", sans-serif';
const INK = "#12304a";
const ORANGE = "#f47230";
const WORDS = {
  en: { label: "Scam warning", draft: "DRAFT", simulated: "Sample, made from simulated chats" },
  ta: { label: "மோசடி எச்சரிக்கை", draft: "DRAFT", simulated: "மாதிரி: சோதனை உரையாடல்களில் இருந்து உருவாக்கப்பட்டது" },
};

export function wrap(text, fits) {
  const rows = [];
  let row = "";
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const next = row ? `${row} ${word}` : word;
    if (!row || fits(next)) row = next;
    else { rows.push(row); row = word; }
  }
  return row ? [...rows, row] : rows;
}

export async function drawPoster(canvas, { text, lang, footer, simulated, draft }) {
  const w = WORDS[lang];
  const everything = [text.title, ...text.lines, footer, w.label, w.simulated, w.draft].join(" ");
  // Without this the first drawing uses a fallback font. A font that fails to load is no reason to show nothing.
  await Promise.all([500, 650].map((weight) => document.fonts.load(`${weight} 40px ${FONT}`, everything))).catch(() => {});
  Object.assign(canvas, SIZE);
  const c = canvas.getContext("2d");
  const width = SIZE.width - 2 * M;
  const font = (weight, size) => { c.font = `${weight} ${size}px ${FONT}`; };
  const rowsOf = (string, max) => wrap(string, (s) => c.measureText(s).width <= max);
  /** The largest size at which the text fits. `gap` is the space between points, in lines of text. */
  const fit = (weight, from, to, max, height, leading, strings, gap = 0) => {
    for (let size = from; ; size -= 2) {
      font(weight, size);
      const blocks = strings.map((s) => rowsOf(s, max));
      const total = blocks.reduce((sum, b) => sum + (b.length * leading + gap) * size, -gap * size);
      if (total <= height || size <= to) return { size, blocks, total };
    }
  };

  c.fillStyle = "#fff";
  c.fillRect(0, 0, SIZE.width, SIZE.height);
  c.textBaseline = "alphabetic";

  const title = fit(650, 88, 44, width, 330, 1.14, [text.title]);
  const headHeight = 150 + title.total + 48;
  c.fillStyle = INK;
  c.fillRect(0, 0, SIZE.width, headHeight);
  c.fillStyle = ORANGE;
  font(650, 40);
  c.fillText(w.label, M, 100);
  c.fillStyle = "#fff";
  font(650, title.size);
  title.blocks[0].forEach((row, i) => c.fillText(row, M, 150 + title.size * (0.86 + i * 1.14)));

  const foot = fit(650, 44, 26, width, 130, 1.25, [footer]);
  const footTop = SIZE.height - foot.total - 80;
  c.fillStyle = ORANGE;
  c.fillRect(0, footTop, SIZE.width, SIZE.height - footTop);
  c.fillStyle = INK;
  font(650, foot.size);
  foot.blocks[0].forEach((row, i) => c.fillText(row, M, footTop + 40 + foot.size * (0.9 + i * 1.25)));

  const top = headHeight + 56;
  const bottom = footTop - (simulated ? 84 : 48);
  const gap = 0.6;
  const body = fit(500, 46, 14, width - 44, bottom - top, 1.32, text.lines, gap);
  let y = top;
  for (const rows of body.blocks) {
    c.fillStyle = ORANGE;
    c.fillRect(M, y + body.size * 0.32, 16, 16);
    c.fillStyle = INK;
    font(500, body.size);
    rows.forEach((row, i) => c.fillText(row, M + 44, y + body.size * (0.92 + i * 1.32)));
    y += (rows.length * 1.32 + gap) * body.size;
  }
  if (simulated) {
    c.fillStyle = "#586c7c";
    font(500, 26);
    c.fillText(w.simulated, M, footTop - 28);
  }
  if (draft) {
    c.save();
    c.translate(SIZE.width / 2, SIZE.height / 2);
    c.rotate(-Math.PI / 7);
    c.textAlign = "center";
    c.globalAlpha = 0.13;
    c.fillStyle = "#b92526";
    font(650, 300);
    c.fillText(w.draft, 0, 100);
    c.restore();
  }
}
