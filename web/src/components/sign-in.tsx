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
    <main className="grid min-h-svh place-items-center p-4">
      <form
        className="relative w-full max-w-md overflow-hidden rounded-[10px] border bg-bond p-8 sm:p-10"
        noValidate
        onSubmit={submit}
      >
        <Seal
          className="-top-12 -end-12 sm:-top-16 sm:-end-16 pointer-events-none absolute opacity-60 max-sm:size-40"
          label="Sentinel seal"
          seed="sentinel"
          size={220}
          value={0.55}
        />
        <div className="relative flex flex-col gap-1">
          <h1 className="text-3xl">Sentinel</h1>
          <p className="max-w-48 text-muted-foreground text-sm sm:max-w-64">Anti-money-laundering compliance for the bank.</p>
        </div>

        <div className="relative mt-10 flex flex-col gap-5">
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
          <Button className="mt-2" size="lg" type="submit">
            Sign in
          </Button>
        </div>
      </form>
    </main>
  );
}
