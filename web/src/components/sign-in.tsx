import { useState } from "react";
import { Seal } from "@/components/seal";
import { Button } from "@/components/ui/button";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Select, SelectItem, SelectPopup, SelectTrigger, SelectValue } from "@/components/ui/select";
import { type Role, snapshot } from "@/lib/snapshot";

export interface SessionUser {
  name: string;
  role: Role;
}

const roleItems = (Object.keys(snapshot.roles) as Role[]).map((r) => ({ label: snapshot.roles[r].title, value: r }));

const FACTS: [string, string][] = [
  ["Policies", String(Object.keys(snapshot.policy_titles).length)],
  ["Open alerts", String(snapshot.queue.filter((q) => q.status === "Open").length)],
  ["Models", String(snapshot.models.length)],
];

export function SignIn({ onSignIn }: { onSignIn: (u: SessionUser) => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState<Role>("analyst");
  const [error, setError] = useState<string | null>(null);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) {
      setError("Enter the name your administrator set up.");
      return;
    }
    onSignIn({ name: name.trim(), role });
  }

  return (
    <main className="grid min-h-svh lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
      {/* Dark island: the brand side is always dark, whatever the page theme. */}
      <section
        className="grain relative isolate flex flex-col justify-between gap-12 overflow-hidden bg-bg px-6 py-8 sm:px-10 lg:px-14 lg:py-12"
        data-theme="dark"
      >
        <div aria-hidden="true" className="hairline-grid mask-b absolute inset-0 -z-10 opacity-70" />
        <div
          aria-hidden="true"
          className="absolute -top-40 -left-32 -z-10 size-[36rem] rounded-full blur-3xl"
          style={{ background: "radial-gradient(circle, var(--glow-1), transparent 65%)" }}
        />
        <div
          aria-hidden="true"
          className="absolute -right-40 bottom-[-12rem] -z-10 size-[40rem] rounded-full blur-3xl"
          style={{ background: "radial-gradient(circle, var(--glow-2), transparent 60%)" }}
        />
        <div
          aria-hidden="true"
          className="absolute top-1/3 right-1/4 -z-10 size-[22rem] rounded-full blur-3xl"
          style={{ background: "radial-gradient(circle, var(--glow-3), transparent 65%)" }}
        />

        <div className="flex items-center gap-3">
          <Seal seed="sentinel" size={36} value={0.55} />
          <span className="font-medium text-lead tracking-[-0.02em]">Sentinel</span>
        </div>

        <div className="flex flex-col gap-8 lg:gap-10">
          <Seal className="max-lg:hidden" glow label="Sentinel mark" seed="sentinel" size={168} value={0.55} />
          <h1 className="font-display max-w-[14ch] text-display-2">
            Every alert, <em>accounted</em> <span className="text-living">for.</span>
          </h1>
          <p className="max-w-md text-lead text-text-2">
            Anti-money-laundering compliance for the bank: a ranked alert queue, policy checks against the FATF
            Recommendations, and a watcher that proposes changes for a person to approve.
          </p>
        </div>

        <dl className="grid max-w-md grid-cols-3 gap-6 border-t pt-6">
          {FACTS.map(([k, v]) => (
            <div key={k}>
              <dt className="eyebrow">{k}</dt>
              <dd className="mt-1 text-metric tracking-[-0.02em]">{v}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="flex items-center justify-center px-4 py-10 sm:px-10">
        <form className="flex w-full max-w-sm animate-rise flex-col" noValidate onSubmit={submit}>
          <p className="eyebrow">Sign in</p>
          <h2 className="mt-2 text-h1">Welcome back</h2>
          <p className="mt-2 text-muted-foreground">Use the name and role your administrator set up.</p>

          <div className="mt-8 flex flex-col gap-5">
            <Field invalid={!!error} name="name">
              <FieldLabel>Name</FieldLabel>
              <Input
                autoComplete="username"
                autoFocus
                onChange={(e) => {
                  setName(e.target.value);
                  setError(null);
                }}
                placeholder="A. Mensah"
                type="text"
                value={name}
              />
              {error && <FieldError match>{error}</FieldError>}
            </Field>
            <Field name="password">
              <FieldLabel>Password</FieldLabel>
              <Input autoComplete="current-password" type="password" />
            </Field>
            <Field name="role">
              <FieldLabel>Role</FieldLabel>
              <Select items={roleItems} onValueChange={(v) => v && setRole(v as Role)} value={role}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectPopup>
                  {roleItems.map((r) => (
                    <SelectItem key={r.value} value={r.value}>
                      {r.label}
                    </SelectItem>
                  ))}
                </SelectPopup>
              </Select>
              <FieldDescription>
                In this prototype you choose a role and any password works. Nothing you do is saved.
              </FieldDescription>
            </Field>
            <Button className="mt-2" size="lg" type="submit" variant="accent">
              Sign in
            </Button>
          </div>
        </form>
      </section>
    </main>
  );
}
