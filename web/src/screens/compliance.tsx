import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleCheckIcon, DownloadIcon, OctagonAlertIcon, TriangleAlertIcon } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button } from "@/components/ui/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Label } from "@/components/ui/label";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { toastManager } from "@/components/ui/toast";
import { count, dateTime, humanize, pct, runLabel, shortDate } from "@/lib/format";
import { api, download } from "@/lib/api";
import { useMeta } from "@/lib/meta";
import type { AuditTrail, FatfScore, PolicyScore, Run, TrendPoint } from "@/lib/snapshot";
import { cn } from "@/lib/utils";

function Rule({ value, label }: { value: number | null; label: string }) {
  const weak = value != null && value < 95;
  return (
    <span className="flex items-center gap-3">
      <span aria-hidden="true" className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-bg-sunken">
        <span
          className={cn("absolute inset-y-0 start-0 rounded-full", weak ? "bg-negative" : "bg-pulse")}
          style={{ width: `${value ?? 0}%` }}
        />
      </span>
      <span className={cn("tabular flex w-20 items-center justify-end gap-1 font-mono text-small", weak && "text-negative")}>
        <span className="sr-only">{label} </span>
        {weak && <TriangleAlertIcon aria-label="Below 95%" className="size-3.5" />}
        {pct(value)}
      </span>
    </span>
  );
}

const enc = encodeURIComponent;

export function ComplianceScreen() {
  const { policy_titles } = useMeta();
  const qc = useQueryClient();
  const runsQ = useQuery({ queryFn: () => api<Run[]>("/runs"), queryKey: ["runs"] });
  const runs = runsQ.data ?? [];
  const [picked, setPicked] = useState<string | null>(null);
  const runId = picked ?? runs[0]?.run_id ?? "";
  const [event, setEvent] = useState("all");
  const idx = runs.findIndex((r) => r.run_id === runId);
  const run = runs[idx];
  const prev = runs[idx + 1];
  const policiesQ = useQuery({
    enabled: !!runId,
    queryFn: () => api<PolicyScore[]>(`/runs/${enc(runId)}/policies`),
    queryKey: ["runs", runId, "policies"],
  });
  const fatfQ = useQuery({
    enabled: !!runId,
    queryFn: () => api<FatfScore[]>(`/runs/${enc(runId)}/fatf`),
    queryKey: ["runs", runId, "fatf"],
  });
  const trendQ = useQuery({ queryFn: () => api<TrendPoint[]>("/trend"), queryKey: ["trend"] });
  // The unfiltered trail gives the chain check, the event list and the chain preview; a filter is a second request.
  const auditQ = useQuery({ queryFn: () => api<AuditTrail>("/audit"), queryKey: ["audit", "all"] });
  const filteredQ = useQuery({
    enabled: event !== "all",
    queryFn: () => api<AuditTrail>(`/audit?event=${enc(event)}`),
    // Its own key: sharing ["audit", "all"] with the full trail would refetch the full trail through this query.
    queryKey: ["audit", "event", event],
  });
  const audit = auditQ.data;
  const policies = policiesQ.data ?? [];
  const fatf = fatfQ.data ?? [];
  const runItems = runs.map((r) => ({
    label: `${runLabel(r.run_id)}, data as of ${shortDate(r.as_of)}${r.includes_drafts ? " (test)" : ""}`,
    value: r.run_id,
  }));
  const eventItems = [
    { label: "All events", value: "all" },
    ...(audit?.events ?? []).map((e) => ({ label: humanize(e), value: e })),
  ];
  const trail = (event === "all" ? audit : filteredQ.data)?.rows ?? [];
  const trend = useMemo(() => (trendQ.data ?? []).map((t) => ({ ...t, label: runLabel(t.run_id) })), [trendQ.data]);
  const chain = (audit?.rows ?? []).slice(0, 4).reverse();
  const [asTable, setAsTable] = useState(false);
  const spot = (e: React.PointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty("--mx", `${((e.clientX - r.left) / r.width) * 100}%`);
    e.currentTarget.style.setProperty("--my", `${((e.clientY - r.top) / r.height) * 100}%`);
  };

  const exportPack = useMutation({
    mutationFn: (id: string) => download(`/runs/${enc(id)}/evidence`),
    onError: (e) => toastManager.add({ description: e.message, title: "No evidence pack", type: "error" }),
    onSuccess: (name) => {
      void qc.invalidateQueries({ queryKey: ["audit"] }); // the export itself is now on the trail
      toastManager.add({
        description: `${name}: the run's outputs, its audit entries and every file's fingerprint. The export is on the audit trail.`,
        title: "Evidence pack downloaded",
        type: "success",
      });
    },
  });

  const failed = [runsQ, policiesQ, fatfQ, trendQ, auditQ, filteredQ].find((q) => q.isError);
  if (failed) return <ScreenMessage title="Couldn't load compliance">{failed.error?.message}</ScreenMessage>;
  if (runsQ.data && !runs.length) {
    return (
      <ScreenMessage title="No assessment runs yet">
        Run <code className="font-mono">amlengine assess</code>, then{" "}
        <code className="font-mono">amlengine dashboard load</code>.
      </ScreenMessage>
    );
  }
  if (!run || !audit) return <ScreenSkeleton />;
  const t = run.totals;
  const rate = 100 * t.control_pass_rate;
  const delta = prev ? rate - 100 * prev.totals.control_pass_rate : null;

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-8 p-4 lg:p-8">
      <div className="flex flex-wrap items-center gap-3">
        <Select items={runItems} onValueChange={(v) => v && setPicked(v as string)} value={runId}>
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
        <span className="text-muted-foreground text-small">
          Country profile version {run.profile_version}
          {run.includes_drafts ? ", test run on draft policies" : ""}
          {!run.data_current ? ", older dataset" : ""}
        </span>
        <Button
          className="ms-auto"
          disabled={exportPack.isPending}
          onClick={() => exportPack.mutate(run.run_id)}
          variant="outline"
        >
          {exportPack.isPending ? <Spinner /> : <DownloadIcon aria-hidden="true" />}
          Export evidence pack
        </Button>
      </div>

      <section
        className="spotlight grain grid grid-cols-[minmax(0,1fr)] gap-8 overflow-hidden rounded-xl border bg-surface p-6 shadow-md sm:p-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]"
        onPointerMove={spot}
      >
        <div>
          <p className="eyebrow">Control pass rate</p>
          <p className="mt-3 font-display text-display-2">
            {pct(rate, 2).replace("%", "")}
            <span className="text-living">%</span>
          </p>
          <p className="mt-4 max-w-md text-lead text-text-2">
            of {count(t.control_records_checked)} records passed their control checks.
          </p>
          <ul className="mt-4 flex flex-wrap gap-2 text-small">
            <li className="inline-flex items-center gap-1.5 rounded-full bg-negative-soft px-3 py-1 text-negative">
              <OctagonAlertIcon aria-hidden="true" className="size-3.5" />
              {count(t.breaches)} breaches
            </li>
            <li className="inline-flex items-center gap-1.5 rounded-full bg-warning-soft px-3 py-1 text-warning">
              <TriangleAlertIcon aria-hidden="true" className="size-3.5" />
              {count(t.red_flags)} red flags from detection rules
            </li>
            <li className="inline-flex items-center gap-1.5 rounded-full bg-bg-sunken px-3 py-1 text-text-2">
              {count(t.insufficient_evidence)} without enough evidence, counted as not passed
            </li>
          </ul>
          <p className="mt-4 text-muted-foreground text-small">
            {delta == null
              ? "First run on record."
              : delta === 0
                ? "Same as the run before."
                : `${delta > 0 ? "Up" : "Down"} ${Math.abs(delta).toFixed(2)} points on the run before.`}
          </p>
        </div>
        <div className="flex flex-col justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 text-h3">
              {audit.intact ? (
                <CircleCheckIcon aria-hidden="true" className="size-4.5 text-positive" />
              ) : (
                <OctagonAlertIcon aria-hidden="true" className="size-4.5 text-negative" />
              )}
              Audit trail {audit.intact ? "intact" : "broken"}
            </h2>
            <p className="mt-1 text-muted-foreground text-small">
              {audit.intact
                ? `All ${audit.entries} entries are intact. Each one carries the fingerprint of the one before, so a change anywhere breaks the chain.`
                : `The chain is broken: ${audit.explanation}`}
            </p>
          </div>
          <ol aria-label="Latest audit entries, oldest first" className="flex items-center">
            {chain.map((r, i) => (
              <Fragment key={r.hash}>
                {i > 0 && (
                  <li
                    aria-hidden="true"
                    className={cn("h-px w-4 shrink-0", i === 1 && "max-sm:hidden", audit.intact ? "bg-pulse-line" : "bg-negative")}
                  />
                )}
                <li
                  className={cn(
                    "flex min-w-0 flex-1 flex-col rounded-md border bg-surface-2 px-2.5 py-2",
                    i === chain.length - 1 && "border-pulse-line/60 shadow-[0_0_0_3px_var(--pulse-soft)]",
                    i === 0 && "max-sm:hidden",
                  )}
                  title={humanize(r.event)}
                >
                  <span className="truncate text-micro">{humanize(r.event).replace(/^Dashboard (.)/, (_, c: string) => c.toUpperCase())}</span>
                  <span className="font-mono text-[11px] text-muted-foreground">{r.hash.slice(0, 8)}</span>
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
          <div className="tabular overflow-x-auto">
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
                {policiesQ.isPending && <LoadingRows cols={5} />}
                {policies.map((p) => (
                  <TableRow key={p.policy}>
                    <TableCell className="max-w-96 whitespace-normal py-3">
                      <span className="font-mono text-small text-text-2">{p.policy}</span>{" "}
                      <span>{policy_titles[p.policy]}</span>
                      <span className="eyebrow block">FATF {p.fatf.join(", ")}</span>
                    </TableCell>
                    <TableCell>
                      {p.kind === "control" ? (
                        <Rule label={`${p.policy} pass rate`} value={p.score} />
                      ) : (
                        <span className="text-muted-foreground text-small">Detection rule, raised {count(p.failed)} flags</span>
                      )}
                    </TableCell>
                    <TableCell className="text-end">{count(p.applicable)}</TableCell>
                    <TableCell className={cn("text-end", p.kind === "control" && p.failed > 0 && "text-negative")}>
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
          {fatfQ.isPending && <Skeleton className="mt-4 h-24 w-full" />}
          <ul>
            {fatf.map((r) => (
              <li className="grid gap-2 border-b py-4 sm:grid-cols-[8rem_minmax(0,1fr)_16rem] sm:items-center" key={r.recommendation}>
                <span className="font-medium">{r.recommendation}</span>
                <span className="text-muted-foreground text-small">
                  {count(r.passed)} of {count(r.applicable)} records passed, across {r.policies}
                </span>
                <Rule label={`${r.recommendation} pass rate`} value={r.score} />
              </li>
            ))}
          </ul>
        </TabsPanel>

        <TabsPanel className="pt-4" value="trend">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <p className="text-muted-foreground text-small">
              Control pass rate for each run. Hollow points used an older dataset.
            </p>
            <div className="flex items-center gap-2">
              <Label className="font-normal text-muted-foreground text-small" htmlFor="trend-table">
                Show as table
              </Label>
              <Switch checked={asTable} id="trend-table" onCheckedChange={setAsTable} />
            </div>
          </div>
          {asTable ? (
            <div className="tabular overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>Run</TableHead>
                    <TableHead>Dataset</TableHead>
                    <TableHead className="text-end">Pass rate</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {trend.map((r) => (
                    <TableRow key={r.run_id}>
                      <TableCell>{r.label}</TableCell>
                      <TableCell className="text-muted-foreground">{r.data_current ? "Current" : "Older"}</TableCell>
                      <TableCell className="text-end font-mono">{Number(r.control_pass_rate).toFixed(2)}%</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <div className="h-72">
              <ResponsiveContainer height="100%" width="100%">
                <AreaChart data={trend} margin={{ bottom: 0, left: 0, right: 12, top: 8 }}>
                  <defs>
                    <linearGradient id="trend-wash" x1="0" x2="0" y1="0" y2="1">
                      <stop offset="0%" stopColor="var(--series-1)" stopOpacity={0.16} />
                      <stop offset="100%" stopColor="var(--series-1)" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="var(--grid-line)" vertical={false} />
                  <XAxis
                    axisLine={{ stroke: "var(--border)" }}
                    dataKey="label"
                    fontFamily="var(--font-mono)"
                    fontSize={11}
                    interval="preserveStartEnd"
                    minTickGap={28}
                    stroke="var(--muted)"
                    tickLine={false}
                  />
                  <YAxis
                    allowDataOverflow
                    axisLine={false}
                    domain={[(min: number) => Math.floor(min * 2) / 2, 100]}
                    fontFamily="var(--font-mono)"
                    fontSize={11}
                    stroke="var(--muted)"
                    tickFormatter={(v: number) => `${v.toFixed(1)}%`}
                    tickLine={false}
                    width={52}
                  />
                  <Tooltip
                    contentStyle={{
                      background: "var(--elevated)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      boxShadow: "var(--shadow-lg)",
                      color: "var(--text)",
                      fontSize: 12,
                    }}
                    cursor={{ stroke: "var(--border-strong)", strokeWidth: 1 }}
                    formatter={(v) => [`${Number(v).toFixed(2)}%`, "Pass rate"]}
                    labelStyle={{ color: "var(--muted)", fontFamily: "var(--font-mono)" }}
                  />
                  <Area
                    activeDot={{ fill: "var(--series-1)", r: 4.5, stroke: "var(--surface)", strokeWidth: 2 }}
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
                          fill={payload.data_current ? "var(--series-1)" : "var(--surface)"}
                          key={index}
                          r={3.5}
                          stroke="var(--series-1)"
                          strokeWidth={2}
                        />
                      );
                    }}
                    fill="url(#trend-wash)"
                    stroke="var(--series-1)"
                    strokeWidth={2}
                    type="linear"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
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
            <span className="text-muted-foreground text-small">Newest first, latest {trail.length}</span>
          </div>
          <div className="tabular overflow-x-auto">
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
                {event !== "all" && filteredQ.isPending && <LoadingRows cols={5} />}
                {trail.map((r) => (
                  <TableRow key={r.hash}>
                    <TableCell className="text-muted-foreground">{dateTime(r.ts)}</TableCell>
                    <TableCell>{humanize(r.event)}</TableCell>
                    <TableCell>{r.actor}</TableCell>
                    <TableCell className="max-w-96 truncate text-muted-foreground text-xs">
                      {typeof r.details === "string" ? r.details : JSON.stringify(r.details)}
                    </TableCell>
                    <TableCell className="font-mono text-muted-foreground text-micro">{r.hash.slice(0, 10)}</TableCell>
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

function LoadingRows({ cols }: { cols: number }) {
  return Array.from({ length: 4 }, (_, i) => (
    <TableRow className="hover:bg-transparent" key={i}>
      {Array.from({ length: cols }, (_, j) => (
        <TableCell key={j}>
          <Skeleton className="h-4 w-full" />
        </TableCell>
      ))}
    </TableRow>
  ));
}

function ScreenSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading compliance" className="mx-auto flex max-w-6xl flex-col gap-8 p-4 lg:p-8">
      <Skeleton className="h-9 w-80" />
      <Skeleton className="h-64 w-full rounded-xl" />
      <Skeleton className="h-48 w-full" />
    </div>
  );
}

function ScreenMessage({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="grid h-[calc(100svh-3.5rem)] place-items-center p-6">
      <Empty>
        <EmptyHeader>
          <EmptyTitle>{title}</EmptyTitle>
          <EmptyDescription>{children}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  );
}
