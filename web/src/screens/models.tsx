import { CheckIcon, XIcon } from "lucide-react";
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
        <p className="font-display text-2xl">
          {inUse ? `${inUse} of ${models.length} models in use` : `None of the ${models.length} models is in use yet`}
        </p>
        <p className="mt-2 text-muted-foreground">
          A model scores real cases only when its card is approved, its validation passed and its file matches the
          fingerprint on the card. Retraining makes a new candidate; the approved version keeps running.
        </p>
      </div>

      <div className="grid gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <div className="flex flex-col gap-6">
          <ul aria-label="Models" className="border-t">
            {models.map((x) => (
              <li key={x.name}>
                <button
                  aria-pressed={x.name === selected}
                  className={cn(
                    "grid w-full grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-0.5 border-b px-4 py-3.5 text-left outline-none transition-colors hover:bg-accent focus-visible:bg-accent",
                    x.name === selected && "bg-bond shadow-[inset_3px_0_0_var(--intaglio)] hover:bg-bond",
                  )}
                  onClick={() => setSelected(x.name)}
                  type="button"
                >
                  <span className="font-display">{humanize(x.kind)}</span>
                  <span className={cn("text-sm", x.approved ? "text-intaglio" : "text-warning-foreground")}>
                    {x.approved ? "In use" : "Awaiting approval"}
                  </span>
                  <span className="text-muted-foreground text-sm">{PURPOSE[x.kind] ?? x.name}</span>
                  <span className="text-muted-foreground text-sm">Validation {x.validation}</span>
                </button>
              </li>
            ))}
          </ul>

          {m && (
            <article className="rounded-[10px] border bg-bond p-6 sm:p-8">
              <div className="flex items-start gap-5">
                <Seal className="hidden sm:block" seed={m.sha256} size={72} value={m.approved ? 0.4 : 0.15} />
                <div className="min-w-0">
                  <h2 className="text-xl">{m.name}</h2>
                  <p className="mt-1 text-muted-foreground text-sm">
                    File fingerprint {m.sha256.slice(0, 16)}. {m.approved ? "Card approved." : `Not in use: ${m.problems.join("; ")}.`}
                  </p>
                </div>
              </div>
              <h3 className="mt-6 text-base">Validation</h3>
              <ul className="mt-2">
                {m.checks.map((c) => (
                  <li className="grid grid-cols-[1.25rem_minmax(0,1fr)_auto] items-baseline gap-3 border-b py-2.5 text-sm" key={c.name}>
                    {c.passed ? (
                      <CheckIcon aria-label="Passed" className="size-4 self-center text-intaglio" />
                    ) : (
                      <XIcon aria-label="Failed" className="size-4 self-center text-seal" />
                    )}
                    <span>
                      {humanize(c.name)} <span className="text-muted-foreground">must be {rule(c.name, c.rule)}</span>
                    </span>
                    <span className={cn("font-medium", !c.passed && "text-seal")}>{fmt(c.name, c.value)}</span>
                  </li>
                ))}
              </ul>
              <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2 text-sm">
                {Object.entries(m.measures).map(([k, v]) => (
                  <div key={k}>
                    <dt className="text-muted-foreground text-xs">{humanize(k)}</dt>
                    <dd>{fmt(k, v)}</dd>
                  </div>
                ))}
              </dl>
            </article>
          )}
        </div>

        <div className="flex flex-col gap-8">
          <section>
            <h2 className="text-base">Analyst feedback</h2>
            {fb.total ? (
              <>
                <p className="mt-1 text-muted-foreground text-sm">
                  {fb.total} decisions so far, latest {fb.latest ? shortDate(fb.latest) : "–"}.
                </p>
                <div className="mt-3 h-40">
                  <ResponsiveContainer height="100%" width="100%">
                    <BarChart data={byDay}>
                      <CartesianGrid stroke="var(--guilloche)" strokeDasharray="2 4" vertical={false} />
                      <XAxis dataKey="day" fontSize={11} stroke="var(--muted-foreground)" tickFormatter={shortDate} />
                      <YAxis allowDecimals={false} fontSize={11} stroke="var(--muted-foreground)" width={28} />
                      <Tooltip />
                      <Bar dataKey="n" fill="var(--intaglio)" name="Decisions" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </>
            ) : (
              <p className="mt-2 max-w-sm text-muted-foreground text-sm">
                No decisions recorded yet. When analysts mark queue items true or false positive, they show up here
                and feed the next retrain.
              </p>
            )}
          </section>

          <section className="border-t pt-6">
            <h2 className="text-base">Maintenance</h2>
            <p className="mt-1 text-muted-foreground text-sm">Both are written to the audit trail.</p>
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
                <Button onClick={retrain}>Build new candidate</Button>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
