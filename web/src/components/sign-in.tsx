import { useState } from "react";
import { Seal } from "@/components/seal";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, FieldError, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Spinner } from "@/components/ui/spinner";
import type { Meta } from "@/lib/api";
import { usePublicFacts, useSignIn } from "@/lib/session";

export type SessionUser = Meta["user"];

/** `notice` explains why someone is back here, for example after their session ended. */
export function SignIn({ notice }: { notice?: string | null }) {
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [missing, setMissing] = useState<"name" | "password" | null>(null);
  const facts = usePublicFacts();
  const signIn = useSignIn();
  const FACTS: [string, string][] = [
    ["Policies", facts.data ? String(facts.data.policies) : "–"],
    ["Profile version", facts.data?.profile_version ? `v${facts.data.profile_version}` : "–"],
  ];

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setMissing("name");
    if (!password) return setMissing("password");
    signIn.mutate({ name: name.trim(), password });
  }

  const serverError = signIn.error?.message;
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

        <dl className="grid max-w-md grid-cols-2 gap-6 border-t pt-6">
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
          <p className="mt-2 text-muted-foreground">Use the name and password your administrator set up.</p>

          {notice && (
            <Alert className="mt-6" variant="info">
              <AlertTitle>Signed out</AlertTitle>
              <AlertDescription>{notice}</AlertDescription>
            </Alert>
          )}
          {facts.data?.demo && (
            <Alert className="mt-6" variant="warning">
              <AlertTitle>Demo copy</AlertTitle>
              <AlertDescription>
                Sentinel is running on a separate copy with invented watcher proposals. Decisions here don't touch
                the real records.
              </AlertDescription>
            </Alert>
          )}
          {facts.data && !facts.data.users_set_up && (
            <Alert className="mt-6" variant="warning">
              <AlertTitle>No one can sign in yet</AlertTitle>
              <AlertDescription>
                On the server, add a user: <code className="font-mono">amlengine dashboard users add NAME ROLE</code>
              </AlertDescription>
            </Alert>
          )}
          {facts.isError && (
            <Alert className="mt-6" variant="error">
              <AlertTitle>Can't reach Sentinel</AlertTitle>
              <AlertDescription>{facts.error.message}</AlertDescription>
            </Alert>
          )}

          <div className="mt-8 flex flex-col gap-5">
            <Field invalid={missing === "name"} name="name">
              <FieldLabel>Name</FieldLabel>
              <Input
                autoComplete="username"
                autoFocus
                onChange={(e) => {
                  setName(e.target.value);
                  setMissing(null);
                  signIn.reset();
                }}
                placeholder="A. Mensah"
                type="text"
                value={name}
              />
              {missing === "name" && <FieldError match>Enter the name your administrator set up.</FieldError>}
            </Field>
            <Field invalid={missing === "password" || !!serverError} name="password">
              <FieldLabel>Password</FieldLabel>
              <Input
                autoComplete="current-password"
                onChange={(e) => {
                  setPassword(e.target.value);
                  setMissing(null);
                  signIn.reset();
                }}
                type="password"
                value={password}
              />
              {missing === "password" && <FieldError match>Enter your password.</FieldError>}
              {serverError && <FieldError match>{serverError}</FieldError>}
            </Field>
            <Button className="mt-2" disabled={signIn.isPending} size="lg" type="submit" variant="accent">
              {signIn.isPending && <Spinner />}
              Sign in
            </Button>
          </div>

          {!!facts.data?.demo_accounts.length && (
            <div className="mt-10 border-t pt-6">
              <p className="eyebrow">Demo accounts</p>
              <p className="mt-1 text-muted-foreground text-sm">One per role. Pick one to sign in as it.</p>
              <ul className="mt-4 flex flex-col gap-2">
                {facts.data.demo_accounts.map((a) => (
                  <li className="flex items-center gap-3 rounded-lg border px-3 py-2" key={a.name}>
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-sm">{a.title}</p>
                      <p className="truncate font-mono text-muted-foreground text-xs">
                        {a.name} · {a.password}
                      </p>
                    </div>
                    <Button
                      disabled={signIn.isPending}
                      onClick={() => {
                        setName(a.name);
                        setPassword(a.password);
                        setMissing(null);
                        signIn.mutate({ name: a.name, password: a.password });
                      }}
                      size="sm"
                      type="button"
                      variant="outline"
                    >
                      Use
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </form>
      </section>
    </main>
  );
}
