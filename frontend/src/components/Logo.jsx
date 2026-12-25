/** The Thoondil mark: a fishing hook whose line joins two points. The hook takes the text colour. */
export default function Logo({ className }) {
  return (
    <svg viewBox="230 110 570 825" className={className} aria-hidden="true">
      <g fill="none" stroke="currentColor" strokeWidth="56" strokeLinecap="round" strokeLinejoin="round">
        <path d="M365 200 512 307Q551 336 551 385V742A140 148 0 0 1 271 756C271 704 290 684 312 656M551 338 714 254" />
        <path d="M340 614 362 738 312 700Z" fill="currentColor" strokeWidth="20" />
      </g>
      <g fill="var(--shared)"><circle cx="365" cy="200" r="78" /><circle cx="714" cy="254" r="73" /></g>
    </svg>
  );
}
