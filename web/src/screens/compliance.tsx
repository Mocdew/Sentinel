import { DownloadIcon } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { toastManager } from "@/components/ui/toast";
import { count, dateTime, humanize, pct, runLabel, shortDate } from "@/lib/format";
import { snapshot } from "@/lib/snapshot";
import { cn } from "@/lib/utils";

function Rule({ value, label }: { value: number | null; label: string }) {
  const weak = value != null && value < 95;
  return (
    <span className="flex items-center gap-3">
      <span aria-hidden="true" className="relative h-1.5 flex-1 rounded-full bg-guilloche/50">
        <span
          className={cn("absolute inset-y-0 start-0 rounded-full", weak ? "bg-seal" : "bg-intaglio")}
          style={{ width: `${value ?? 0}%` }}
        />
      </span>
      <span className={cn("w-14 text-end text-sm", weak && "text-seal")}>
        <span className="sr-only">{label} </span>
        {pct(value)}
      </span>
    </span>
  );
}

export function ComplianceScreen() {
  const runs = snapshot.runs;
  const [runId, setRunId] = useState(snapshot.audit_run_id ?? runs[0]?.run_id);
  const [event, setEvent] = useState("all");
  const idx = runs.findIndex((r) => r.run_id === runId);
  const run = runs[idx];
  const prev = runs[idx + 1];
  const policies = snapshot.by_policy[runId] ?? [];
  const fatf = snapshot.by_fatf[runId] ?? [];
  const runItems = runs.map((r) => ({
    label: `${runLabel(r.run_id)}, data as of ${shortDate(r.as_of)}${r.includes_drafts ? " (test)" : ""}`,
    value: r.run_id,
  }));
  const eventItems = [
    { label: "All events", value: "all" },
    ...(snapshot.audit.events ?? []).map((e) => ({ label: humanize(e), value: e })),
  ];
  const trail = snapshot.audit.rows.filter((r) => event === "all" || r.event === event);
  const trend = useMemo(() => snapshot.trend.map((t) => ({ ...t, label: runLabel(t.run_id) })), []);
  const chain = snapshot.audit.rows.slice(0, 4).reverse();

  if (!run) return null;
  const t = run.totals;
  const rate = 100 * t.control_pass_rate;
  const delta = prev ? rate - 100 * prev.totals.control_pass_rate : null;

  function exportPack() {
    const id = toastManager.add({ title: "Building the evidence pack…", type: "loading" });
    setTimeout(
      () =>
        toastManager.update(id, {
          description: `Run outputs, its audit entries and every file's fingerprint. Prototype: no file written.`,
          title: "Evidence pack ready",
          type: "success",
        }),
      1200,
    );
  }

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-8 p-4 lg:p-8">
      <div className="flex flex-wrap items-center gap-3">
        <Select items={runItems} onValueChange={(v) => v && setRunId(v as string)} value={runId}>
          <SelectTrigger aria-label="Run" className="w-auto min-w-72">
            <SelectValue />
          </SelectTrigger>
          <SelectPopup>
            {runItems.map((r) => (
              <SelectItem key={r.value} value={r.value}>
                {r.label}
              </SelectItem>
            ))}
          </SelectPopup>
        </Select>
        <span className="text-muted-foreground text-sm">
          Country profile version {run.profile_version}
          {run.includes_drafts ? ", test run on draft policies" : ""}
          {!run.data_current ? ", older dataset" : ""}
        </span>
        <Button className="ms-auto" onClick={exportPack} variant="outline">
          <DownloadIcon aria-hidden="true" />
          Export evidence pack
        </Button>
      </div>

      <section className="grid grid-cols-[minmax(0,1fr)] gap-8 rounded-[10px] border bg-bond p-6 sm:p-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div>
          <p className="font-display text-6xl leading-none tracking-tight">{pct(rate, 2)}</p>
          <p className="mt-4 max-w-md text-base leading-relaxed">
            of {count(t.control_records_checked)} records passed their control checks.{" "}
            <span className="text-seal">{count(t.breaches)} breaches</span>, {count(t.red_flags)} red flags from
            detection rules, and {count(t.insufficient_evidence)} records without enough evidence, which count as not
            passed.
          </p>
          <p className="mt-2 text-muted-foreground text-sm">
            {delta == null
              ? "First run on record."
              : delta === 0
                ? "Same as the run before."
                : `${delta > 0 ? "Up" : "Down"} ${Math.abs(delta).toFixed(2)} points on the run before.`}
          </p>
        </div>
        <div className="flex flex-col justify-between gap-4">
          <div>
            <h2 className="text-base">Audit trail</h2>
            <p className="mt-1 text-muted-foreground text-sm">
              {snapshot.audit.intact
                ? `All ${snapshot.audit.entries} entries are intact. Each one carries the fingerprint of the one before, so a change anywhere breaks the chain.`
                : `The chain is broken: ${snapshot.audit.explanation}`}
            </p>
          </div>
          <ol aria-label="Latest audit entries, oldest first" className="flex items-center">
            {chain.map((r, i) => (
              <Fragment key={r.hash}>
                {i > 0 && (
                  <li
                    aria-hidden="true"
                    className={cn("h-0.5 w-4 shrink-0", i === 1 && "max-sm:hidden", snapshot.audit.intact ? "bg-intaglio" : "bg-seal")}
                  />
                )}
                <li
                  className={cn("flex min-w-0 flex-1 flex-col rounded-md border border-intaglio/40 px-2 py-1.5", i === 0 && "max-sm:hidden")}
                  title={humanize(r.event)}
                >
                  <span className="truncate text-xs">{humanize(r.event).replace(/^Dashboard (.)/, (_, c: string) => c.toUpperCase())}</span>
                  <span className="text-[11px] text-muted-foreground">{r.hash.slice(0, 8)}</span>
                </li>
              </Fragment>
            ))}
          </ol>
        </div>
      </section>

      <Tabs defaultValue="policy">
        <div className="overflow-x-auto [scrollbar-width:none]">
          <TabsList variant="underline">
            <TabsTab value="policy">Policy register</TabsTab>
            <TabsTab value="fatf">FATF Recommendations</TabsTab>
            <TabsTab value="trend">Over time</TabsTab>
            <TabsTab value="audit">Audit entries</TabsTab>
          </TabsList>
        </div>

        <TabsPanel className="pt-2" value="policy">
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>Policy</TableHead>
                  <TableHead className="w-64">Passed</TableHead>
                  <TableHead className="text-end">Checked</TableHead>
                  <TableHead className="text-end">Failed</TableHead>
                  <TableHead className="text-end">No evidence</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {policies.map((p) => (
                  <TableRow key={p.policy}>
                    <TableCell className="max-w-96 whitespace-normal py-3">
                      <span className="font-medium">{p.policy}</span>{" "}
                      <span className="text-muted-foreground">{snapshot.policy_titles[p.policy]}</span>
                      <span className="block text-muted-foreground text-xs">FATF {p.fatf.join(", ")}</span>
                    </TableCell>
                    <TableCell>
                      {p.kind === "control" ? (
                        <Rule label={`${p.policy} pass rate`} value={p.score} />
                      ) : (
                        <span className="text-muted-foreground text-sm">Detection rule, raised {count(p.failed)} flags</span>
                      )}
                    </TableCell>
                    <TableCell className="text-end">{count(p.applicable)}</TableCell>
                    <TableCell className={cn("text-end", p.kind === "control" && p.failed > 0 && "text-seal")}>
                      {p.kind === "control" ? count(p.failed) : "–"}
                    </TableCell>
                    <TableCell className="text-end text-muted-foreground">{count(p.insufficient)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TabsPanel>

        <TabsPanel className="pt-2" value="fatf">
          <ul>
            {fatf.map((r) => (
              <li className="grid gap-2 border-b py-4 sm:grid-cols-[8rem_minmax(0,1fr)_16rem] sm:items-center" key={r.recommendation}>
                <span className="font-display">{r.recommendation}</span>
                <span className="text-muted-foreground text-sm">
                  {count(r.passed)} of {count(r.applicable)} records passed, across {r.policies}
                </span>
                <Rule label={`${r.recommendation} pass rate`} value={r.score} />
              </li>
            ))}
          </ul>
        </TabsPanel>

        <TabsPanel className="pt-4" value="trend">
          <p className="mb-3 text-muted-foreground text-sm">Control pass rate for each run. Hollow points used an older dataset.</p>
          <div className="h-72">
            <ResponsiveContainer height="100%" width="100%">
              <LineChart data={trend} margin={{ bottom: 0, left: 0, right: 12, top: 8 }}>
                <CartesianGrid stroke="var(--guilloche)" strokeDasharray="2 4" vertical={false} />
                <XAxis dataKey="label" fontSize={11} stroke="var(--muted-foreground)" tickLine={false} />
                <YAxis
                  allowDataOverflow
                  domain={[(min: number) => Math.floor(min * 2) / 2, 100]}
                  fontSize={11}
                  stroke="var(--muted-foreground)"
                  tickFormatter={(v: number) => `${v.toFixed(1)}%`}
                  tickLine={false}
                  width={48}
                />
                <Tooltip
                  contentStyle={{ background: "var(--bond)", border: "1px solid var(--border)", borderRadius: 6, fontSize: 12 }}
                  formatter={(v) => [`${Number(v).toFixed(2)}%`, "Pass rate"]}
                />
                <Line
                  dataKey="control_pass_rate"
                  dot={(props) => {
                    const { cx, cy, payload, index } = props as {
                      cx: number;
                      cy: number;
                      index: number;
                      payload: { data_current: boolean };
                    };
                    return (
                      <circle
                        cx={cx}
                        cy={cy}
                        fill={payload.data_current ? "var(--intaglio)" : "var(--paper)"}
                        key={index}
                        r={3.5}
                        stroke="var(--intaglio)"
                        strokeWidth={1.5}
                      />
                    );
                  }}
                  stroke="var(--intaglio)"
                  strokeWidth={1.5}
                  type="linear"
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </TabsPanel>

        <TabsPanel className="flex flex-col gap-3 pt-4" value="audit">
          <div className="flex items-center gap-3">
            <Select items={eventItems} onValueChange={(v) => v && setEvent(v as string)} value={event}>
              <SelectTrigger aria-label="Event" className="w-auto min-w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectPopup>
                {eventItems.map((e) => (
                  <SelectItem key={e.value} value={e.value}>
                    {e.label}
                  </SelectItem>
                ))}
              </SelectPopup>
            </Select>
            <span className="text-muted-foreground text-sm">Newest first, latest {snapshot.audit.rows.length}</span>
          </div>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>When</TableHead>
                  <TableHead>What happened</TableHead>
                  <TableHead>Who</TableHead>
                  <TableHead>Details</TableHead>
                  <TableHead>Fingerprint</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {trail.map((r) => (
                  <TableRow key={r.hash}>
                    <TableCell className="text-muted-foreground">{dateTime(r.ts)}</TableCell>
                    <TableCell>{humanize(r.event)}</TableCell>
                    <TableCell>{r.actor}</TableCell>
                    <TableCell className="max-w-96 truncate text-muted-foreground text-xs">
                      {typeof r.details === "string" ? r.details : JSON.stringify(r.details)}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-xs">{r.hash.slice(0, 10)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TabsPanel>
      </Tabs>
    </div>
  );
}
