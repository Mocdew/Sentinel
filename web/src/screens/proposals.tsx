import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon, ChevronRightIcon, ExternalLinkIcon, FlaskConicalIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { StatusMark } from "@/components/seal";
import {
  AlertDialog,
  AlertDialogClose,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogPopup,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { toastManager } from "@/components/ui/toast";
import { dateTime, humanize, shortDate } from "@/lib/format";
import { api } from "@/lib/api";
import { useMeta } from "@/lib/meta";
import type { Proposal } from "@/lib/snapshot";
import { cn } from "@/lib/utils";

const CHANGE_LABEL: Record<string, string> = {
  country_added: "Country added",
  country_removed: "Country removed",
  entry_added: "List entry added",
  entry_amended: "List entry amended",
  entry_removed: "List entry removed",
  list_loaded: "List loaded",
  obligation: "New obligation",
  publication_unmatched: "New publication",
};

const KEY = ["proposals"] as const;

export function ProposalsScreen({ onCount }: { onCount: (n: number) => void }) {
  const qc = useQueryClient();
  const query = useQuery({ queryFn: () => api<Proposal[]>("/proposals?decided=true"), queryKey: KEY });
  const [fresh, setFresh] = useState<string | null>(null);
  const all = query.data ?? [];
  const pending = all.filter((p) => p.status === "pending");
  const decided = all.filter((p) => p.status !== "pending");
  useEffect(() => {
    if (query.data) onCount(pending.length);
  }, [onCount, pending.length, query.data]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mobileDetail, setMobileDetail] = useState(false);
  const selected = all.find((p) => p.id === selectedId) ?? pending[0] ?? all[0];

  const decide = useMutation({
    mutationFn: ({ p, approve, note }: { p: Proposal; approve: boolean; note: string }) =>
      api<{ message: string; proposal: Proposal }>(`/proposals/${encodeURIComponent(p.id)}/decision`, {
        body: { approve, note },
        method: "POST",
      }),
    onError: (e) => toastManager.add({ description: e.message, title: "Not saved", type: "error" }),
    onSuccess: (res, { approve }) => {
      qc.setQueryData<Proposal[]>(KEY, (rows) => rows?.map((x) => (x.id === res.proposal.id ? res.proposal : x)));
      void qc.invalidateQueries({ queryKey: KEY });
      setSelectedId(res.proposal.id);
      setFresh(res.proposal.id);
      toastManager.add({
        description: res.message,
        title: approve ? `${res.proposal.id} approved` : `${res.proposal.id} rejected`,
        type: approve ? "success" : "info",
      });
    },
  });

  if (query.isError) return <ScreenMessage title="Couldn't load the proposals">{query.error.message}</ScreenMessage>;
  if (query.data && !all.length) {
    return (
      <ScreenMessage title="Nothing to decide">
        The regulatory watcher hasn't proposed any changes yet. They appear here after it reads its sources:{" "}
        <code className="font-mono">amlengine watch run --live</code>.
      </ScreenMessage>
    );
  }
  const loading = !query.data;

  const row = (p: Proposal) => (
    <li key={p.id}>
      <button
        aria-current={p.id === selectedId || undefined}
        className={cn(
          "flex w-full flex-col gap-1 border-b px-5 py-3.5 text-left outline-none transition-colors duration-200 hover:bg-text/4 focus-visible:bg-text/4",
          p.id === selectedId && "bg-surface shadow-[inset_2px_0_0_var(--pulse)] hover:bg-surface",
        )}
        onClick={() => {
          setSelectedId(p.id);
          setFresh(null);
          setMobileDetail(true);
        }}
        type="button"
      >
        <span className="flex items-baseline justify-between gap-3">
          <span className="eyebrow">{CHANGE_LABEL[p.change.kind] ?? humanize(p.change.kind)}</span>
          <span
            className={cn(
              "font-mono text-micro",
              p.status === "pending"
                ? "text-faint"
                : p.status === "approved"
                  ? "text-positive"
                  : p.status === "rejected"
                    ? "text-negative"
                    : "text-muted-foreground",
            )}
          >
            {p.status === "pending" ? p.id : humanize(p.status)}
          </span>
        </span>
        <span className="line-clamp-2 font-medium text-small leading-snug">{p.summary}</span>
      </button>
    </li>
  );

  return (
    <div className="grid h-[calc(100svh-3.5rem)] min-h-0 lg:grid-cols-[21rem_minmax(0,1fr)]">
      <aside className={cn("flex min-h-0 flex-col border-e bg-bg-sunken/60", mobileDetail && "max-lg:hidden")}>
        <div className="border-b px-5 pt-5 pb-4">
          <p className="flex items-baseline gap-2">
            <span className="font-display text-display-3 leading-none">{loading ? "–" : pending.length}</span>
            <span className="eyebrow">to decide</span>
          </p>
          <p className="mt-3 text-muted-foreground text-small">
            Drafted by the regulatory watcher from what it read. Nothing changes until you approve.
          </p>
        </div>
        <ScrollArea className="min-h-0 flex-1">
          {loading && (
            <div aria-busy="true" aria-label="Loading the proposals" className="flex flex-col">
              {Array.from({ length: 6 }, (_, i) => (
                <div className="flex flex-col gap-2 border-b px-5 py-3.5" key={i}>
                  <Skeleton className="h-3 w-1/3" />
                  <Skeleton className="h-4 w-5/6" />
                </div>
              ))}
            </div>
          )}
          {!loading && !pending.length && (
            <p className="px-5 py-6 text-muted-foreground text-small">Every proposal has a decision.</p>
          )}
          <ul aria-label="Proposals to decide">{pending.map(row)}</ul>
          <Collapsible>
            <CollapsibleTrigger className="flex w-full items-center gap-1.5 px-5 py-3 text-muted-foreground text-small hover:text-foreground">
              <ChevronRightIcon aria-hidden="true" className="size-4 transition-transform in-data-panel-open:rotate-90" />
              Decided ({decided.length})
            </CollapsibleTrigger>
            <CollapsiblePanel>
              <ul aria-label="Decided proposals">{decided.map(row)}</ul>
            </CollapsiblePanel>
          </Collapsible>
        </ScrollArea>
      </aside>
      <section className={cn("min-h-0 min-w-0", !mobileDetail && "max-lg:hidden")}>
        {selected && (
          <ProposalDoc
            busy={decide.isPending}
            fresh={fresh === selected.id}
            key={selected.id}
            onBack={() => setMobileDetail(false)}
            onDecide={(p, approve, note) =>
              decide.mutateAsync({ approve, note, p }).then(
                () => true,
                () => false,
              )
            }
            p={selected}
          />
        )}
      </section>
    </div>
  );
}

function ProposalDoc({
  p,
  fresh,
  busy,
  onDecide,
  onBack,
}: {
  p: Proposal;
  fresh: boolean;
  busy: boolean;
  /** Resolves true once the server has saved it; the reason is kept if it wasn't. */
  onDecide: (p: Proposal, approve: boolean, note: string) => Promise<boolean>;
  onBack: () => void;
}) {
  const { policy_titles } = useMeta();
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);

  function start(approve: boolean) {
    if (!note.trim()) {
      setError("Give your reason. It's kept on record with your decision.");
      return;
    }
    if (approve) setConfirm(true);
    else void onDecide(p, false, note.trim());
  }

  const what =
    p.target.type === "new_policy"
      ? "a new draft policy"
      : `the ${humanize(p.target.type).toLowerCase()} “${humanize(p.target.name ?? "")}”`;

  return (
    <ScrollArea className="h-full">
      <div className="mx-auto max-w-3xl p-4 lg:p-8">
        <Button className="mb-3 lg:hidden" onClick={onBack} size="sm" variant="ghost">
          <ArrowLeftIcon aria-hidden="true" />
          Proposals
        </Button>
        <article className="overflow-hidden rounded-lg border bg-surface shadow-md">
          <header className="relative overflow-hidden p-6 sm:p-8">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -top-24 -right-24 size-80 rounded-full blur-3xl"
              style={{ background: "radial-gradient(circle, var(--glow-1), transparent 65%)" }}
            />
            <p className="eyebrow relative">
              Proposal {p.id} · {CHANGE_LABEL[p.change.kind] ?? humanize(p.change.kind)} · FATF {p.source.fatf.join(", ")}
            </p>
            <h2 className="relative mt-3 max-w-[24ch] font-display text-display-3">{p.summary}</h2>
            <p className="relative mt-4 max-w-prose text-muted-foreground">
              Approving changes {what} and keeps the current version, so it can be restored.
            </p>
            {p.status !== "pending" && (
              <div className="absolute end-6 top-6 sm:end-8 sm:top-8">
                <StatusMark
                  fresh={fresh}
                  icon={p.status === "approved" ? "check" : p.status === "rejected" ? "x" : undefined}
                  tone={p.status === "approved" ? "positive" : p.status === "rejected" ? "negative" : "info"}
                >
                  {humanize(p.status)}
                </StatusMark>
              </div>
            )}
          </header>

          <section className="border-t px-6 py-6 sm:px-8">
            <h3 className="eyebrow">The change</h3>
            <Redline next={p.new_value} prev={p.old_value} />
          </section>

          <section className="border-t px-6 py-6 sm:px-8">
            <h3 className="eyebrow">Exhibit: the source</h3>
            <figure className="mt-4 rounded-md bg-bg-sunken p-5">
              <blockquote className="border-pulse border-s-2 ps-4 text-lead">{p.change.evidence}</blockquote>
              <figcaption className="mt-4 text-muted-foreground text-small">
                <a
                  className="inline-flex items-center gap-1 text-foreground underline decoration-border-strong underline-offset-4 transition-colors hover:decoration-pulse"
                  href={p.source.url}
                  rel="noreferrer"
                  target="_blank"
                >
                  {p.source.title}
                  <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                </a>
                , read {dateTime(p.source.fetched_at)}. A copy is kept with fingerprint{" "}
                <span className="font-mono text-text-2">{p.source.snapshot_sha256.slice(0, 12)}</span>.
              </figcaption>
            </figure>
            {p.fixture && (
              <p className="mt-4 flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2.5 text-small text-warning">
                <FlaskConicalIcon aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                <span>
                  <strong className="font-medium">Test source.</strong> Invented, from the Gate 4 test pages. No live
                  regulator page has been read yet.
                </span>
              </p>
            )}
          </section>

          <section className="border-t px-6 py-6 sm:px-8">
            <h3 className="eyebrow">Policies it affects</h3>
            {p.affected_policies.length ? (
              <ul className="mt-2">
                {p.affected_policies.map((id) => (
                  <li className="flex gap-4 border-b py-2.5 text-small last:border-b-0" key={id}>
                    <span className="w-16 shrink-0 font-mono text-text-2">{id}</span>
                    <span className="text-muted-foreground">{policy_titles[id] ?? ""}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-muted-foreground text-sm">None yet. Approving creates a draft policy for review.</p>
            )}
          </section>

          {p.status === "pending" ? (
            <section className="border-t bg-bg-sunken/60 px-6 py-6 sm:px-8">
              <Field invalid={!!error} name="reason">
                <FieldLabel>Your reason</FieldLabel>
                <Textarea
                  onChange={(e) => {
                    setNote(e.target.value);
                    setError(null);
                  }}
                  placeholder="Checked against the FATF statement of 24 October"
                  rows={3}
                  value={note}
                />
                <FieldDescription>Kept on the audit trail with your name.</FieldDescription>
                {error && <FieldError match>{error}</FieldError>}
              </Field>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button disabled={busy} onClick={() => start(true)} variant="accent">
                  {busy && <Spinner />}
                  Approve change
                </Button>
                <Button disabled={busy} onClick={() => start(false)} variant="outline">
                  Reject
                </Button>
              </div>
            </section>
          ) : (
            <section className="border-t px-6 py-6 sm:px-8">
              <h3 className="eyebrow">Decision</h3>
              <p className="mt-2 text-sm">
                {humanize(p.status)} by {p.decision?.by === "watcher" ? "the watcher" : p.decision?.by}
                {p.decision?.on ? ` on ${shortDate(p.decision.on)}` : ""}.
              </p>
              <p className="mt-1 text-muted-foreground text-sm">{p.decision?.note || "No reason recorded."}</p>
            </section>
          )}
        </article>

        <AlertDialog onOpenChange={setConfirm} open={confirm}>
          <AlertDialogPopup>
            <AlertDialogHeader>
              <AlertDialogTitle>Approve {p.id}?</AlertDialogTitle>
              <AlertDialogDescription>
                This writes a new version of {what}. The current version is kept, and the next assessment run uses the
                new one.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogClose render={<Button variant="ghost" />}>Cancel</AlertDialogClose>
              <AlertDialogClose onClick={() => void onDecide(p, true, note.trim())} render={<Button variant="accent" />}>
                Approve change
              </AlertDialogClose>
            </AlertDialogFooter>
          </AlertDialogPopup>
        </AlertDialog>
      </div>
    </ScrollArea>
  );
}

/** Legal-style redline: removed items struck through in Seal, added items underlined in Intaglio. */
function Redline({ prev, next }: { prev: unknown; next: unknown }) {
  const list = (v: unknown) => (Array.isArray(v) ? v.map(String) : null);
  const a = list(prev);
  const b = list(next);

  if (a || b) {
    const before = a ?? [];
    const after = b ?? [];
    const kept = after.filter((x) => before.includes(x));
    const added = after.filter((x) => !before.includes(x));
    const removed = before.filter((x) => !after.includes(x));
    return (
      <p className="mt-3 flex flex-wrap items-baseline gap-x-2 gap-y-2 text-lead">
        {kept.map((x) => (
          <span key={`k${x}`}>{x}</span>
        ))}
        {removed.map((x) => (
          <del className="rounded-sm bg-negative-soft px-1.5 text-negative decoration-2" key={`r${x}`}>
            {x}
          </del>
        ))}
        {added.map((x) => (
          <ins className="rounded-sm bg-positive-soft px-1.5 text-positive no-underline [text-decoration:underline_2px] [text-underline-offset:5px]" key={`a${x}`}>
            {x}
          </ins>
        ))}
        {!kept.length && !added.length && !removed.length && <span className="text-muted-foreground">No entries</span>}
        <span className="eyebrow basis-full pt-1">
          {added.length ? `${added.length} added` : ""}
          {added.length && removed.length ? ", " : ""}
          {removed.length ? `${removed.length} removed` : ""}
          {kept.length ? `${added.length || removed.length ? ", " : ""}${kept.length} unchanged` : ""}
        </span>
      </p>
    );
  }

  const show = (v: unknown) =>
    v == null ? null : typeof v === "object" ? (
      <dl className="flex flex-col gap-1 text-sm">
        {Object.entries(v as Record<string, unknown>).map(([k, x]) => (
          <div className="flex gap-3" key={k}>
            <dt className="w-32 shrink-0 text-muted-foreground">{humanize(k)}</dt>
            <dd className="truncate">{typeof x === "string" && x.length > 24 ? `${x.slice(0, 12)}…` : String(x)}</dd>
          </div>
        ))}
      </dl>
    ) : (
      String(v)
    );

  return (
    <div className="mt-3 grid gap-4 sm:grid-cols-2">
      <div>
        <p className="eyebrow">Now</p>
        <div className={cn("mt-1", prev != null && "text-negative line-through decoration-2")}>
          {show(prev) ?? <span className="text-muted-foreground no-underline">Nothing yet</span>}
        </div>
      </div>
      <div>
        <p className="eyebrow">Proposed</p>
        <div className="mt-1 text-positive">{show(next)}</div>
      </div>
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
