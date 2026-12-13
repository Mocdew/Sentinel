import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Seal, StatusMark, type StatusTone } from "@/components/seal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Kbd } from "@/components/ui/kbd";
import { Label } from "@/components/ui/label";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { toastManager } from "@/components/ui/toast";
import { dateTime, humanize, money, runLabel, shortDate, sourceLabel } from "@/lib/format";
import { api } from "@/lib/api";
import { useMeta } from "@/lib/meta";
import type { Detail, QueueItem, Run } from "@/lib/snapshot";
import { cn } from "@/lib/utils";

type Action = "true_positive" | "false_positive" | "escalate" | "note";
const STATUS_TONE: Record<string, StatusTone> = {
  Escalated: "warning",
  "False positive": "positive",
  "True positive": "negative",
};

const nameOf = (q: QueueItem) => q.customer_name ?? q.customer_id;
const itemPath = (runId: string, itemId: string) => `/queue/${encodeURIComponent(runId)}/${encodeURIComponent(itemId)}`;

interface ActResult {
  message: string;
  status: string | null;
}

export function QueueScreen({ onCount }: { onCount: (n: number) => void }) {
  const qc = useQueryClient();
  const runs = useQuery({ queryFn: () => api<Run[]>("/queue/runs"), queryKey: ["queue-runs"] });
  const run = runs.data?.[0];
  const runId = run?.run_id ?? "";
  // Decided items come too, so "Show decided items" and the open count need no second request.
  const queue = useQuery({
    enabled: !!run,
    queryFn: () => api<QueueItem[]>(`/queue/${encodeURIComponent(runId)}?decided=true`),
    queryKey: ["queue", runId],
  });
  const [showDecided, setShowDecided] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [fresh, setFresh] = useState<string | null>(null);
  const [mobileDetail, setMobileDetail] = useState(false);

  const all = queue.data ?? [];
  const items = all.filter(
    (q) => showDecided || q.status === "Open" || q.status === "Escalated" || q.item_id === fresh,
  );
  const openCount = all.filter((q) => q.status === "Open").length;
  useEffect(() => {
    if (queue.data) onCount(openCount);
  }, [onCount, openCount, queue.data]);
  const selected =
    items.find((q) => q.item_id === selectedId) ?? items.find((q) => q.status === "Open") ?? items[0];

  const move = useCallback(
    (step: number) => {
      if (!items.length) return;
      const i = Math.max(0, items.findIndex((q) => q.item_id === selected?.item_id));
      setSelectedId(items[Math.min(items.length - 1, Math.max(0, i + step))].item_id);
      setFresh(null);
    },
    [items, selected],
  );

  const decide = useMutation({
    mutationFn: ({ item, action, note }: { item: QueueItem; action: Action; note: string }) =>
      api<ActResult>(`${itemPath(runId, item.item_id)}/actions`, { body: { action, note }, method: "POST" }),
    onError: (e) => toastManager.add({ description: e.message, title: "Not saved", type: "error" }),
    onSuccess: (res, { item, action }) => {
      if (res.status) {
        qc.setQueryData<QueueItem[]>(["queue", runId], (rows) =>
          rows?.map((q) => (q.item_id === item.item_id ? { ...q, status: res.status as string } : q)),
        );
      }
      void qc.invalidateQueries({ queryKey: ["queue", runId] });
      void qc.invalidateQueries({ queryKey: ["queue-item", runId, item.item_id] });
      toastManager.add({
        description: res.message,
        title: action === "note" ? "Note added" : (res.status ?? "Saved"),
        type: "success",
      });
      if (action === "note") return;
      setFresh(item.item_id);
      if (action !== "escalate") {
        const next = all.find((q) => q.status === "Open" && q.item_id !== item.item_id && q.rank > item.rank);
        if (next)
          setTimeout(() => {
            setSelectedId(next.item_id);
            setFresh(null);
          }, 900);
      }
    },
  });

  if (runs.isError || queue.isError) {
    return <ScreenMessage title="Couldn't load the queue">{(runs.error ?? queue.error)?.message}</ScreenMessage>;
  }
  if (runs.data && !run) {
    return (
      <ScreenMessage title="No ranked queue yet">
        Run <code className="font-mono">amlengine assess --ml</code>, then{" "}
        <code className="font-mono">amlengine dashboard load</code>.
      </ScreenMessage>
    );
  }
  const loading = !queue.data;

  return (
    <div className="grid h-[calc(100svh-3.5rem)] min-h-0 lg:grid-cols-[21rem_minmax(0,1fr)]">
      <aside className={cn("flex min-h-0 flex-col border-e bg-bg-sunken/60", mobileDetail && "max-lg:hidden")}>
        <div className="flex flex-col gap-3 border-b px-5 pt-5 pb-4">
          <div className="flex items-baseline justify-between gap-2">
            <p className="flex items-baseline gap-2">
              <span className="font-display text-display-3 leading-none">{loading ? "–" : openCount}</span>
              <span className="eyebrow">open</span>
            </p>
            {run?.includes_drafts && <Badge variant="warning">Test run</Badge>}
          </div>
          <p className="text-muted-foreground text-small">
            Run of {run ? runLabel(run.run_id) : "–"}, data as of {run ? shortDate(run.as_of) : "–"}. Ranked by
            likelihood.
          </p>
          <div className="flex items-center justify-between">
            <Label className="font-normal text-muted-foreground text-small" htmlFor="show-decided">
              Show decided items
            </Label>
            <Switch checked={showDecided} id="show-decided" onCheckedChange={setShowDecided} />
          </div>
        </div>
        <ScrollArea className="min-h-0 flex-1">
          <ol aria-label="Alert queue">
            {items.map((q) => {
              const active = q.item_id === selected?.item_id;
              return (
                <li key={q.item_id}>
                  <button
                    aria-current={active || undefined}
                    className={cn(
                      "tabular grid w-full grid-cols-[2rem_minmax(0,1fr)_auto] items-baseline gap-x-2 border-b px-5 py-3 text-left outline-none transition-colors duration-200 hover:bg-text/4 focus-visible:bg-text/4",
                      active && "bg-surface shadow-[inset_2px_0_0_var(--pulse)] hover:bg-surface",
                    )}
                    onClick={() => {
                      setSelectedId(q.item_id);
                      setFresh(null);
                      setMobileDetail(true);
                    }}
                    type="button"
                  >
                    <span className="font-mono text-faint text-micro">{String(q.rank).padStart(2, "0")}</span>
                    <span className="truncate font-medium">{nameOf(q)}</span>
                    <span className={cn("font-mono text-small", q.probability >= 0.8 ? "text-negative" : "text-text-2")}>
                      {Math.round(q.probability * 100)}%
                    </span>
                    <span />
                    <span className="truncate text-muted-foreground text-micro">{sourceLabel(q.source)}</span>
                    <span className="text-end text-muted-foreground text-micro">
                      {q.status === "Open" ? shortDate(q.day) : <span className="text-foreground">{q.status}</span>}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
          {loading && (
            <div aria-busy="true" aria-label="Loading the queue" className="flex flex-col">
              {Array.from({ length: 8 }, (_, i) => (
                <div className="flex flex-col gap-2 border-b px-5 py-3.5" key={i}>
                  <Skeleton className="h-4 w-2/3" />
                  <Skeleton className="h-3 w-1/3" />
                </div>
              ))}
            </div>
          )}
          {!loading && !items.length && (
            <div className="px-5 py-12">
              <p className="font-medium text-h3">Queue cleared</p>
              <p className="mt-1 text-muted-foreground text-small">Every item above the review cut-off has a decision.</p>
            </div>
          )}
        </ScrollArea>
        <div className="hidden items-center gap-4 border-t px-5 py-2.5 text-muted-foreground text-micro lg:flex">
          <span className="flex items-center gap-1">
            <Kbd>J</Kbd>
            <Kbd>K</Kbd> move
          </span>
          <span className="flex items-center gap-1">
            <Kbd>T</Kbd>
            <Kbd>F</Kbd>
            <Kbd>E</Kbd> decide
          </span>
        </div>
      </aside>

      <section className={cn("min-h-0 min-w-0", !mobileDetail && "max-lg:hidden")}>
        {selected ? (
          <CaseFile
            busy={decide.isPending}
            fresh={fresh === selected.item_id}
            item={selected}
            key={selected.item_id}
            onAct={(item, action, note) =>
              decide.mutateAsync({ action, item, note }).then(
                () => true,
                () => false,
              )
            }
            onBack={() => setMobileDetail(false)}
            onMove={move}
            runId={runId}
          />
        ) : null}
      </section>
    </div>
  );
}

function CaseFile({
  runId,
  item,
  fresh,
  busy,
  onAct,
  onMove,
  onBack,
}: {
  runId: string;
  item: QueueItem;
  fresh: boolean;
  busy: boolean;
  /** Resolves true once the server has saved it; the note is kept if it wasn't. */
  onAct: (item: QueueItem, action: Action, note: string) => Promise<boolean>;
  onMove: (step: number) => void;
  onBack: () => void;
}) {
  const query = useQuery({
    queryFn: () => api<Detail>(itemPath(runId, item.item_id)),
    queryKey: ["queue-item", runId, item.item_id],
  });
  const detail = query.data;
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);
  const articleRef = useRef<HTMLElement>(null);
  const c = detail?.customer ?? null;
  const history = detail?.history ?? [];
  const decided = item.status !== "Open";

  const decide = useCallback(
    async (action: Action) => {
      if (busy) return;
      if ((action === "escalate" || action === "note") && !note.trim()) {
        setError(action === "escalate" ? "Write what you found before you escalate." : "Write the note first.");
        noteRef.current?.focus();
        return;
      }
      if (!(await onAct(item, action, note.trim()))) return;
      if (action !== "note") {
        // Bring the header back into view so the stamp is seen, even when deciding from far down the file.
        const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        articleRef.current?.scrollIntoView({ behavior: still ? "auto" : "smooth", block: "start" });
      }
      setNote("");
      setError(null);
    },
    [busy, item, note, onAct],
  );

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement;
      if (e.metaKey || e.ctrlKey || e.altKey || t.closest("input, textarea, [contenteditable], [role=menu]")) return;
      const k = e.key.toLowerCase();
      if (k === "j") onMove(1);
      else if (k === "k") onMove(-1);
      else if (k === "t") void decide("true_positive");
      else if (k === "f") void decide("false_positive");
      else if (k === "e") void decide("escalate");
      else return;
      e.preventDefault();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [decide, onMove]);

  const facts: [string, string][] = [
    ["Raised by", sourceLabel(item.source)],
    ["Activity on", shortDate(item.day)],
    ["Rank", String(item.rank)],
    ...(c
      ? ([
          ["Customer type", humanize(String(c.customer_type))],
          ["Risk rating", humanize(String(c.risk_rating))],
          ["Politically exposed", c.is_pep ? "Yes" : "No"],
        ] as [string, string][])
      : []),
  ];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <ScrollArea className="min-h-0 flex-1">
        <div className="mx-auto max-w-4xl p-4 lg:p-8">
          <Button className="mb-3 lg:hidden" onClick={onBack} size="sm" variant="ghost">
            <ArrowLeftIcon aria-hidden="true" />
            Queue
          </Button>
          <article className="scroll-mt-4 overflow-hidden rounded-lg border bg-surface shadow-md" ref={articleRef}>
            <header className="relative flex flex-col gap-6 overflow-hidden p-6 sm:flex-row sm:items-center sm:p-8">
              <div
                aria-hidden="true"
                className="pointer-events-none absolute -top-24 -left-24 size-80 rounded-full blur-3xl"
                style={{
                  background: `radial-gradient(circle, ${item.probability >= 0.8 ? "var(--negative-soft)" : "var(--glow-1)"}, transparent 65%)`,
                }}
              />
              <div className="relative grid place-items-center self-start">
                <Seal label={`Likelihood ${Math.round(item.probability * 100)}%`} seed={item.customer_id} size={132} value={item.probability} />
                <span aria-hidden="true" className="absolute flex flex-col items-center">
                  <span className={cn("text-metric tracking-[-0.03em]", item.probability >= 0.8 ? "text-negative" : "text-foreground")}>
                    {Math.round(item.probability * 100)}
                  </span>
                </span>
              </div>
              <div className="flex min-w-0 flex-1 flex-col gap-4">
                <div>
                  <h2 className="font-display text-display-3">{String(c?.full_name ?? nameOf(item))}</h2>
                  <p className="mt-2 text-muted-foreground text-small">
                    Customer <span className="font-mono text-text-2">{item.customer_id}</span>, likelihood{" "}
                    {Math.round(item.probability * 100)} in 100
                  </p>
                </div>
                <dl className="relative grid grid-cols-2 gap-x-6 gap-y-3 text-small sm:grid-cols-3">
                  {facts.map(([k, v]) => (
                    <div key={k}>
                      <dt className="eyebrow">{k}</dt>
                      <dd className={cn("mt-0.5", k === "Risk rating" && v === "High" && "text-negative")}>{v}</dd>
                    </div>
                  ))}
                </dl>
              </div>
              {decided && (
                <div className="absolute end-6 top-6 sm:end-8 sm:top-8">
                  <StatusMark fresh={fresh} tone={STATUS_TONE[item.status] ?? "info"}>
                    {item.status}
                  </StatusMark>
                </div>
              )}
            </header>

            <section className="border-t px-6 py-6 sm:px-8">
              <h3 className="eyebrow">Why it is here</h3>
              <ol className="mt-3 flex list-none flex-col gap-2.5 [counter-reset:reason]">
                {(item.reasons ?? []).map((r) => (
                  <li
                    className="grid grid-cols-[2rem_1fr] before:pt-0.5 before:font-mono before:text-micro before:text-pulse-text before:content-[counter(reason,decimal-leading-zero)] before:[counter-increment:reason]"
                    key={r}
                  >
                    {r}
                  </li>
                ))}
              </ol>
            </section>

            <Tabs className="border-t" defaultValue="evidence">
              <div className="overflow-x-auto [scrollbar-width:none]">
                <TabsList className="px-6 sm:px-8" variant="underline">
                  <TabsTab value="evidence">Evidence</TabsTab>
                  <TabsTab value="statement">Statement</TabsTab>
                  <TabsTab value="profile">Profile</TabsTab>
                  <TabsTab value="history">History {history.length ? `(${history.length})` : ""}</TabsTab>
                </TabsList>
              </div>

              <TabsPanel className="px-6 pb-6 sm:px-8" value="evidence">
                <Loaded query={query}>{(d) => <Evidence detail={d} />}</Loaded>
              </TabsPanel>
              <TabsPanel className="pb-2" value="statement">
                <Loaded query={query}>{(d) => <Statement detail={d} />}</Loaded>
              </TabsPanel>
              <TabsPanel className="px-6 pt-5 pb-6 sm:px-8" value="profile">
                {c ? (
                  <dl className="grid gap-x-8 gap-y-3 text-sm sm:grid-cols-2">
                    {(
                      [
                        ["Country", c.country],
                        ["Onboarded", c.onboarded_date],
                        ["Identity verified", c.id_verified_date],
                        ["Last KYC review", c.last_kyc_review_date],
                        ["Enhanced due diligence", c.edd_completed_date ?? "Not done"],
                        ["Senior approval", c.senior_approval_date ?? "None"],
                        ["Last sanctions screen", c.last_sanctions_screen_date],
                        ["Accounts", (detail?.accounts ?? []).map((a) => `${a.account_id} (${humanize(String(a.product))})`).join(", ")],
                      ] as [string, unknown][]
                    ).map(([k, v]) => (
                      <div className="flex justify-between gap-4 border-b py-2 text-small" key={k}>
                        <dt className="text-muted-foreground">{k}</dt>
                        <dd className="text-end">{String(v ?? "–")}</dd>
                      </div>
                    ))}
                  </dl>
                ) : detail ? (
                  <p className="text-muted-foreground text-sm">Your role doesn't see customer records.</p>
                ) : (
                  <Loaded query={query}>{() => null}</Loaded>
                )}
              </TabsPanel>
              <TabsPanel className="px-6 pt-5 pb-6 sm:px-8" value="history">
                {history.length ? (
                  <ol className="flex flex-col">
                    {history.map((h) => (
                      <li className="grid grid-cols-[8rem_1fr] gap-4 border-b py-3 text-small" key={h.ts + h.action + h.note}>
                        <span className="tabular text-muted-foreground">{dateTime(h.ts)}</span>
                        <span>
                          {h.actor} marked it {humanize(h.action).toLowerCase()}
                          {h.note && <span className="mt-1 block text-muted-foreground">{h.note}</span>}
                        </span>
                      </li>
                    ))}
                  </ol>
                ) : detail ? (
                  <p className="text-muted-foreground text-sm">No decisions or notes yet.</p>
                ) : (
                  <Loaded query={query}>{() => null}</Loaded>
                )}
              </TabsPanel>
            </Tabs>
          </article>
        </div>
      </ScrollArea>

      <div className="glass border-t px-4 py-4 shadow-none! lg:px-8">
        <div className="mx-auto flex max-w-4xl flex-col gap-3 sm:flex-row sm:items-start">
          <Field className="flex-1" invalid={!!error} name="note">
            <FieldLabel className="sr-only">Note</FieldLabel>
            <Textarea
              onChange={(e) => {
                setNote(e.target.value);
                setError(null);
              }}
              placeholder="What you checked and found. Needed to escalate."
              ref={noteRef}
              rows={2}
              value={note}
            />
            {error && <FieldError match>{error}</FieldError>}
          </Field>
          <div className="grid grid-cols-2 gap-2 sm:w-80">
            <Button className="col-span-2" disabled={busy} onClick={() => decide("escalate")}>
              {busy && <Spinner />}
              Escalate
              <Kbd className="ms-auto hidden border-transparent bg-primary-foreground/16 text-primary-foreground sm:inline-flex">E</Kbd>
            </Button>
            <Button disabled={busy} onClick={() => decide("true_positive")} variant="outline">
              True positive
              <Kbd className="ms-auto hidden sm:inline-flex">T</Kbd>
            </Button>
            <Button disabled={busy} onClick={() => decide("false_positive")} variant="outline">
              False positive
              <Kbd className="ms-auto hidden sm:inline-flex">F</Kbd>
            </Button>
            <Button className="col-span-2" disabled={busy} onClick={() => decide("note")} size="sm" variant="ghost">
              Add note only
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Evidence({ detail }: { detail: Detail }) {
  const { policy_titles } = useMeta();
  const entries = [
    ...detail.flags.map((f) => ({
      key: f.flag_id,
      reasons: f.reasons ?? [],
      score: f.score,
      sub: `Model ${f.model}, ${shortDate(f.date)}`,
      title: `${humanize(f.source)} model`,
    })),
    ...detail.findings.map((f) => ({
      key: `${f.policy_id}-${f.message}`,
      reasons: f.reasons?.length ? f.reasons : [f.message],
      score: undefined,
      sub: `Policy ${f.policy_id}, severity ${f.severity}`,
      title: policy_titles[f.policy_id] ?? f.policy_id,
    })),
    ...detail.alerts.map((a) => ({
      key: a.alert_id,
      reasons: [`Decided ${humanize(a.decision).toLowerCase()}${a.case_id ? `, case ${a.case_id}` : ""}.`],
      score: undefined,
      sub: `Alert ${a.alert_id}, raised ${shortDate(a.created_date)}`,
      title: `${humanize(a.scenario)} alert`,
    })),
  ];
  if (!entries.length)
    return <p className="pt-5 text-muted-foreground text-small">No rule findings or model flags on this customer.</p>;
  return (
    <div className="flex flex-col">
      {entries.map((e) => (
        <section className="border-b py-5 last:border-b-0" key={e.key}>
          <div className="flex items-baseline justify-between gap-4">
            <h4 className="font-medium">{e.title}</h4>
            {e.score != null && (
              <span className={cn("font-mono text-small", e.score >= 0.8 ? "text-negative" : "text-text-2")}>
                score {e.score.toFixed(2)}
              </span>
            )}
          </div>
          <p className="text-muted-foreground text-micro">{e.sub}</p>
          <ul className="mt-2.5 flex flex-col gap-1.5 text-small">
            {e.reasons.map((r) => (
              <li className="border-border-strong border-s-2 ps-3 text-text-2" key={r}>
                {r}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

function Statement({ detail }: { detail: Detail }) {
  const tx = detail.transactions;
  const totalIn = tx.filter((t) => t.direction === "in").reduce((s, t) => s + t.amount, 0);
  const totalOut = tx.filter((t) => t.direction === "out").reduce((s, t) => s + t.amount, 0);
  if (!tx.length) return <p className="px-6 pt-5 text-muted-foreground text-sm sm:px-8">No transactions on file.</p>;
  return (
    <div className="tabular overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="ps-6 sm:ps-8">Date</TableHead>
            <TableHead>Description</TableHead>
            <TableHead className="text-end">Paid in</TableHead>
            <TableHead className="pe-6 text-end sm:pe-8">Paid out</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {tx.map((t) => (
            <TableRow key={t.transaction_id}>
              <TableCell className="ps-6 text-muted-foreground sm:ps-8">{dateTime(t.timestamp)}</TableCell>
              <TableCell>
                {humanize(t.type)}
                {t.counterparty_name ? `, ${t.counterparty_name}` : ""}
                {t.cross_border && (
                  <span className="ms-2 rounded-full bg-info-soft px-2 py-0.5 text-info text-micro">abroad, {t.counterparty_country}</span>
                )}
              </TableCell>
              <TableCell className="text-end text-positive">{t.direction === "in" ? money(t.amount, t.currency) : ""}</TableCell>
              <TableCell className="pe-6 text-end sm:pe-8">{t.direction === "out" ? money(t.amount, t.currency) : ""}</TableCell>
            </TableRow>
          ))}
          <TableRow className="font-medium hover:bg-transparent">
            <TableCell className="ps-6 sm:ps-8" colSpan={2}>
              Total, last {tx.length} transactions
            </TableCell>
            <TableCell className="text-end text-positive">{money(totalIn)}</TableCell>
            <TableCell className="pe-6 text-end sm:pe-8">{money(totalOut)}</TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </div>
  );
}

/** A tab's content once the case file has loaded; a skeleton or the error until then. */
function Loaded({
  query,
  children,
}: {
  query: { data?: Detail; error: Error | null };
  children: (d: Detail) => React.ReactNode;
}) {
  if (query.data) return children(query.data);
  if (query.error) return <p className="px-6 pt-5 text-destructive-foreground text-small sm:px-8">{query.error.message}</p>;
  return (
    <div aria-busy="true" aria-label="Loading the case file" className="flex flex-col gap-3 pt-5">
      <Skeleton className="h-4 w-1/2" />
      <Skeleton className="h-3 w-3/4" />
      <Skeleton className="h-3 w-2/3" />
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
