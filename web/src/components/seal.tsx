import { useMemo } from "react";
import { cn } from "@/lib/utils";

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

/**
 * A guilloche rosette, the security-printing pattern on cheques and banknotes.
 * `value` (0–1) sets how dense and tight the engraving is; `seed` makes each record's seal its own.
 */
export function Seal({
  value,
  seed,
  size = 112,
  label,
  className,
}: {
  value: number;
  seed: string;
  size?: number;
  label?: string;
  className?: string;
}) {
  const paths = useMemo(() => {
    const h = hash(seed);
    // Two engraved bands. In each, strands share one wave but are phase-shifted around the full turn,
    // so they cross into the lattice typical of security printing. Higher value = more, deeper strands.
    const bands = [
      { amp: 5 + value * 4, base: 37, lobes: 9 + (h % 6) },
      { amp: 3.5 + value * 2.5, base: 24.5, lobes: 6 + ((h >> 4) % 4) },
    ];
    const strands = Math.round(6 + value * 8);
    const out: string[] = [];
    for (const b of bands) {
      for (let s = 0; s < strands; s++) {
        const phase = (s / strands) * 2 * Math.PI;
        let d = "";
        for (let i = 0; i <= 480; i++) {
          const t = (i / 480) * 2 * Math.PI;
          const r = b.base + b.amp * Math.sin(b.lobes * t + phase);
          d += `${i ? "L" : "M"}${(50 + r * Math.cos(t)).toFixed(2)} ${(50 + r * Math.sin(t)).toFixed(2)}`;
        }
        out.push(`${d}Z`);
      }
    }
    return out;
  }, [seed, value]);

  const tone = value >= 0.8 ? "var(--seal)" : "var(--intaglio)";

  return (
    <svg
      aria-label={label}
      className={cn("shrink-0", className)}
      height={size}
      role={label ? "img" : undefined}
      viewBox="0 0 100 100"
      width={size}
    >
      <circle cx="50" cy="50" fill="none" r="48" stroke={tone} strokeOpacity="0.5" strokeWidth="0.4" />
      <circle cx="50" cy="50" fill="none" r="46.5" stroke={tone} strokeOpacity="0.35" strokeWidth="0.25" />
      <g fill="none" stroke={tone} strokeOpacity="0.8" strokeWidth={size < 80 ? 0.5 : 0.32}>
        {paths.map((d, i) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: generated geometry, order is stable
          <path d={d} key={i} />
        ))}
      </g>
      <circle cx="50" cy="50" fill="var(--bond)" r="17" />
      <circle cx="50" cy="50" fill="none" r="17" stroke={tone} strokeWidth="0.5" />
      <circle cx="50" cy="50" fill="none" r="15.5" stroke={tone} strokeOpacity="0.4" strokeWidth="0.25" />
    </svg>
  );
}

/** A rubber stamp mark. `fresh` plays the one press animation, answering the decision just made. */
export function Stamp({ children, tone, fresh }: { children: React.ReactNode; tone: "seal" | "intaglio"; fresh?: boolean }) {
  return (
    <span
      className={cn(
        "-rotate-6 inline-flex select-none items-center rounded-[4px] border-2 px-2.5 py-1 font-display text-sm leading-none",
        "shadow-[inset_0_0_0_2px_var(--bond),inset_0_0_0_3px_currentColor]",
        tone === "seal" ? "text-seal" : "text-intaglio",
        fresh && "animate-stamp",
      )}
    >
      {children}
    </span>
  );
}
