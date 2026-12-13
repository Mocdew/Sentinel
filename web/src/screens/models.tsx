import { CheckIcon, CircleDashedIcon, XIcon } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Seal } from "@/components/seal";
import { Button } from "@/components/ui/button";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { toastManager } from "@/components/ui/toast";
import { humanize, shortDate } from "@/lib/format";
import { snapshot } from "@/lib/snapshot";
import { cn } from "@/lib/utils";

function fmt(name: string, v: number) {
  if (/precision|recall|rate|share/i.test(name) || (v > 0 && v < 1)) return `${(v * 100).toFixed(1)}%`;
  return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

function rule(name: string, r: string) {
  const m = r.match(/^([<>=!]+)\s*([\d.]+)$/);
  return m ? `${m[1] === ">=" ? "at least" : m[1] === "<=" ? "at most" : m[1]} ${fmt(name, Number(m[2]))}` : r;
}

const PURPOSE: Record<string, string> = {
  anomaly: "Spots customers whose activity breaks from their own usual pattern.",
  names: "Matches payment parties against sanctions list names.",
  network: "Finds rings of accounts that feed money into one place.",
  ranking: "Orders the alert queue by how likely each item is to be real.",
};

const kindItems = ["anomaly", "network", "names", "ranking"].map((k) => ({ label: humanize(k), value: k }));

export function ModelsScreen() {
  const models = snapshot.models;
  const [selected, setSelected] = useState(models[0]?.name);
  const [kind, setKind] = useState("anomaly");
  const m = models.find((x) => x.name === selected);
  const fb = snapshot.feedback;
  const byDay = Object.entries(fb.by_day).map(([day, n]) => ({ day, n }));
  const inUse = models.filter((x) => x.approved).length;

  function driftCheck() {
    const id = toastManager.add({ title: "Checking for drift…", type: "loading" });
    setTimeout(
      () =>
        toastManager.update(id, {
          description: "Compares this week's inputs and scores with the validation window. Prototype: not run.",
          title: "Drift check started",
          type: "info",
        }),
      900,
    );
  }

  function retrain() {
    const id = toastManager.add({ title: `Building a new ${kind} candidate…`, type: "loading" });
    setTimeout(
      () =>
        toastManager.update(id, {
          description: "It stays a candidate until the model owner approves its card. Prototype: nothing trained.",
          title: `${humanize(kind)} candidate built`,
          type: "success",
        }),
      1500,
    );
  }

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-8 p-4 lg:p-8">
      <div className="max-w-2xl">
        <p className="eyebrow">Model governance</p>
        <p className="mt-3 font-display text-display-3">
          {inUse ? (
            <>
              {inUse} of {models.length} models <em>in use</em>
            </>
          ) : (
            <>
              None of the {models.length} models is <em>in use</em> yet
            </>
          )}
        </p>
        <p className="mt-3 text-muted-foreground">
          A model scores real cases only when its card is approved, its validation passed and its file matches the
          fingerprint on the card. Retraining makes a new candidate; the approved version keeps running.
        </p>
      </div>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex flex-col gap-6">
          <ul aria-label="Models" className="overflow-hidden rounded-lg border bg-surface">
            {models.map((x) => (
              <li key={x.name}>
                <button
                  aria-pressed={x.name === selected}
                  className={cn(
                    "grid w-full grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-0.5 border-b px-4 py-3.5 text-left outline-none transition-colors duration-200 hover:bg-text/4 focus-visible:bg-text/4 in-[li:last-child]:border-b-0",
                    x.name === selected && "bg-surface-2 shadow-[inset_2px_0_0_var(--pulse)] hover:bg-surface-2",
                  )}
                  onClick={() => setSelected(x.name)}
                  type="button"
                >
                  <span className="font-medium">{humanize(x.kind)}</span>
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-micro",
                      x.approved ? "bg-positive-soft text-positive" : "bg-warning-soft text-warning",
                    )}
                  >
                    {x.approved ? (
                      <CheckIcon aria-hidden="true" className="size-3" />
                    ) : (
                      <CircleDashedIcon aria-hidden="true" className="size-3" />
                    )}
                    {x.approved ? "In use" : "Awaiting approval"}
                  </span>
                  <span className="text-muted-foreground text-small">{PURPOSE[x.kind] ?? x.name}</span>
                  <span className="text-muted-foreground text-micro">Validation {x.validation}</span>
                </button>
              </li>
            ))}
          </ul>

          {m && (
            <article className="rounded-lg border bg-surface p-6 shadow-md sm:p-8">
              <div className="flex items-start gap-5">
                <Seal className="hidden sm:block" seed={m.sha256} size={72} value={m.approved ? 0.4 : 0.15} />
                <div className="min-w-0">
                  <h2 className="font-mono text-h3">{m.name}</h2>
                  <p className="mt-1 text-muted-foreground text-small">
                    File fingerprint <span className="font-mono text-text-2">{m.sha256.slice(0, 16)}</span>. {m.approved ? "Card approved." : `Not in use: ${m.problems.join("; ")}.`}
                  </p>
                </div>
              </div>
              <h3 className="eyebrow mt-6">Validation</h3>
              <ul className="mt-2">
                {m.checks.map((c) => (
                  <li className="grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-baseline gap-3 border-b py-2.5 text-small" key={c.name}>
                    {c.passed ? (
                      <CheckIcon aria-label="Passed" className="size-4 self-center text-positive" />
                    ) : (
                      <XIcon aria-label="Failed" className="size-4 self-center text-negative" />
                    )}
                    <span>
                      {humanize(c.name)} <span className="text-muted-foreground">must be {rule(c.name, c.rule)}</span>
                    </span>
                    <span className={cn("tabular font-mono", !c.passed && "text-negative")}>{fmt(c.name, c.value)}</span>
                  </li>
                ))}
              </ul>
              <dl className="mt-5 flex flex-wrap gap-x-8 gap-y-3">
                {Object.entries(m.measures).map(([k, v]) => (
                  <div key={k}>
                    <dt className="eyebrow">{humanize(k)}</dt>
                    <dd className="mt-0.5 text-metric tracking-[-0.02em]">{fmt(k, v)}</dd>
                  </div>
                ))}
              </dl>
            </article>
          )}
        </div>

        <div className="flex flex-col gap-8">
          <section>
            <h2 className="eyebrow">Analyst feedback</h2>
            {fb.total ? (
              <>
                <p className="mt-2 text-muted-foreground text-small">
                  {fb.total} decisions so far, latest {fb.latest ? shortDate(fb.latest) : "–"}.
                </p>
                <div className="mt-3 h-40">
                  <ResponsiveContainer height="100%" width="100%">
                    <BarChart data={byDay}>
                      <CartesianGrid stroke="var(--grid-line)" vertical={false} />
                      <XAxis
                        axisLine={{ stroke: "var(--border)" }}
                        dataKey="day"
                        fontFamily="var(--font-mono)"
                        fontSize={11}
                        stroke="var(--muted)"
                        tickFormatter={shortDate}
                        tickLine={false}
                      />
                      <YAxis allowDecimals={false} axisLine={false} fontFamily="var(--font-mono)" fontSize={11} stroke="var(--muted)" tickLine={false} width={28} />
                      <Tooltip
                        contentStyle={{
                          background: "var(--elevated)",
                          border: "1px solid var(--border)",
                          borderRadius: 10,
                          boxShadow: "var(--shadow-lg)",
                          color: "var(--text)",
                          fontSize: 12,
                        }}
                        cursor={{ fill: "var(--pulse-soft)" }}
                        labelFormatter={(d) => shortDate(String(d))}
                      />
                      <Bar dataKey="n" fill="var(--series-1)" name="Decisions" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </>
            ) : (
              <p className="mt-2 max-w-sm text-muted-foreground text-small">
                No decisions recorded yet. When analysts mark queue items true or false positive, they show up here
                and feed the next retrain.
              </p>
            )}
          </section>

          <section className="border-t pt-6">
            <h2 className="eyebrow">Maintenance</h2>
            <p className="mt-2 text-muted-foreground text-small">Both are written to the audit trail.</p>
            <div className="mt-4 flex flex-col gap-3">
              <Button className="self-start" onClick={driftCheck} variant="outline">
                Check for drift
              </Button>
              <div className="flex gap-2">
                <Select items={kindItems} onValueChange={(v) => v && setKind(v as string)} value={kind}>
                  <SelectTrigger aria-label="Model to retrain" className="flex-1">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectPopup>
                    {kindItems.map((k) => (
                      <SelectItem key={k.value} value={k.value}>
                        {k.label}
                      </SelectItem>
                    ))}
                  </SelectPopup>
                </Select>
                <Button onClick={retrain} variant="accent">
                  Build new candidate
                </Button>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
