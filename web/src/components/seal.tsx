import { ArrowUpRightIcon, CheckIcon, OctagonAlertIcon, XIcon } from "lucide-react";
import { useMemo } from "react";
import { cn } from "@/lib/utils";

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

/**
 * Sentinel's mark: a rosette of interfering waves, drawn as a pulse signal.
 * `value` (0–1) sets how dense and deep the waves run; `seed` makes each record's mark its own.
 * Below 0.8 it is drawn in the Pulse line; at 0.8 and above in the negative status colour,
 * always beside a number so colour is never the only signal.
 */
export function Seal({
  value,
  seed,
  size = 112,
  label,
  glow = false,
  className,
}: {
  value: number;
  seed: string;
  size?: number;
  label?: string;
  /** Soft breathing Pulse glow behind the mark. Brand use only (sign-in). */
  glow?: boolean;
  className?: string;
}) {
  const paths = useMemo(() => {
    const h = hash(seed);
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

  const tone = value >= 0.8 ? "var(--negative)" : "var(--pulse-line)";

  return (
    <span className={cn("relative inline-grid shrink-0 place-items-center", className)} style={{ height: size, width: size }}>
      {glow && (
        <span
          aria-hidden="true"
          className="absolute inset-[-18%] animate-breathe rounded-full blur-2xl"
          style={{ background: "radial-gradient(circle, var(--glow) 0%, var(--glow-2) 45%, transparent 70%)" }}
        />
      )}
      <svg
        aria-label={label}
        className="relative"
        height={size}
        role={label ? "img" : undefined}
        viewBox="0 0 100 100"
        width={size}
      >
        <circle cx="50" cy="50" fill="none" r="48" stroke={tone} strokeOpacity="0.45" strokeWidth="0.4" />
        <g fill="none" stroke={tone} strokeOpacity="0.85" strokeWidth={size < 80 ? 0.55 : 0.34}>
          {paths.map((d, i) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: generated geometry, order is stable
            <path d={d} key={i} />
          ))}
        </g>
        <circle cx="50" cy="50" fill="var(--surface)" r="17" />
        <circle cx="50" cy="50" fill="none" r="17" stroke={tone} strokeWidth="0.5" />
      </svg>
    </span>
  );
}

export type StatusTone = "positive" | "negative" | "warning" | "info";

const TONE: Record<StatusTone, { cls: string; Icon: typeof CheckIcon }> = {
  info: { cls: "bg-info-soft text-info", Icon: ArrowUpRightIcon },
  negative: { cls: "bg-negative-soft text-negative", Icon: OctagonAlertIcon },
  positive: { cls: "bg-positive-soft text-positive", Icon: CheckIcon },
  warning: { cls: "bg-warning-soft text-warning", Icon: ArrowUpRightIcon },
};

/**
 * A decision's status: icon + label on the matching soft fill, never colour alone.
 * `fresh` plays the one entrance (rise), answering the decision just made.
 */
export function StatusMark({
  children,
  tone,
  fresh,
  icon,
  className,
}: {
  children: React.ReactNode;
  tone: StatusTone;
  fresh?: boolean;
  icon?: "check" | "x" | "alert" | "up";
  className?: string;
}) {
  const t = TONE[tone];
  const Icon = icon === "x" ? XIcon : icon === "check" ? CheckIcon : icon === "alert" ? OctagonAlertIcon : icon === "up" ? ArrowUpRightIcon : t.Icon;
  return (
    <span
      className={cn(
        "inline-flex select-none items-center gap-1.5 rounded-full px-3 py-1 font-medium text-small",
        t.cls,
        fresh && "animate-rise",
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5" />
      {children}
    </span>
  );
}
