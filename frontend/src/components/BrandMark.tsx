interface BrandMarkProps {
  className?: string;
}

export default function BrandMark({ className = "" }: BrandMarkProps) {
  return (
    <svg
      className={`brand-mark-svg ${className}`.trim()}
      viewBox="0 0 48 48"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <g transform="translate(2 2) scale(.88)">
        <circle className="brand-ball" cx="16" cy="24" r="11.25" />
        <path
          className="brand-ball-seam"
          d="M10 15c7 3 7 14 15 18 3 1 4-10 7-13l3 8 3-13 3 14 2-6"
        />
      </g>
    </svg>
  );
}
