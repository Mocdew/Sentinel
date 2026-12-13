import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { AppShell, type Counts, INITIAL_COUNTS, type ScreenId, screensFor, type Theme } from "@/components/app-shell";
import { SignIn } from "@/components/sign-in";
import { Spinner } from "@/components/ui/spinner";
import { AnchoredToastProvider, ToastProvider } from "@/components/ui/toast";
import { TooltipProvider } from "@/components/ui/tooltip";
import { onThemeChange, readThemePref, setThemePref } from "@/design-system/theme";
import { type Meta, setUnauthorizedHandler } from "@/lib/api";
import { MetaContext } from "@/lib/meta";
import { SESSION, signedOut, useSession, useSignOut } from "@/lib/session";
import { ComplianceScreen } from "@/screens/compliance";
import { ModelsScreen } from "@/screens/models";
import { ProposalsScreen } from "@/screens/proposals";
import { QueueScreen } from "@/screens/queue";

/** Pulse theme preference (design-system/theme.ts). The reveal spreads from the last click. */
function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(readThemePref);
  const lastPointer = useRef<{ x: number; y: number } | undefined>(undefined);
  useEffect(() => {
    const track = (e: PointerEvent) => {
      lastPointer.current = { x: e.clientX, y: e.clientY };
    };
    window.addEventListener("pointerdown", track, { capture: true });
    const off = onThemeChange(setTheme);
    // "System" follows the OS while it is chosen.
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const follow = () => readThemePref() === "system" && setThemePref("system");
    mq.addEventListener("change", follow);
    return () => {
      window.removeEventListener("pointerdown", track, { capture: true });
      off();
      mq.removeEventListener("change", follow);
    };
  }, []);
  return [theme, (t: Theme) => setThemePref(t, lastPointer.current)];
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchOnWindowFocus: true, retry: 1, staleTime: 15_000 } },
});

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AnchoredToastProvider>
          <TooltipProvider>
            <div className="isolate">
              <Screens />
            </div>
          </TooltipProvider>
        </AnchoredToastProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

function Screens() {
  const [theme, setTheme] = useTheme();
  const qc = useQueryClient();
  const session = useSession();
  const signOut = useSignOut();

  // Any request that finds the session gone sends the user back to sign-in, saying why.
  useEffect(() => {
    setUnauthorizedHandler((e) => {
      qc.clear();
      qc.setQueryData(SESSION, signedOut(e.message));
    });
  }, [qc]);

  if (session.isPending) {
    return (
      <div className="grid min-h-svh place-items-center text-muted-foreground">
        <Spinner aria-label="Loading" />
      </div>
    );
  }
  const meta = session.data?.meta;
  if (!meta) return <SignIn notice={session.isError ? session.error.message : (session.data?.notice ?? null)} />;
  return (
    // Keyed by person and role: each sign-in starts fresh on the first screen that role may open.
    <SignedIn
      key={`${meta.user.name}|${meta.user.role}`}
      meta={meta}
      onSignOut={() => signOut.mutate()}
      onTheme={setTheme}
      theme={theme}
    />
  );
}

function SignedIn({
  meta,
  onSignOut,
  theme,
  onTheme,
}: {
  meta: Meta;
  onSignOut: () => void;
  theme: Theme;
  onTheme: (t: Theme) => void;
}) {
  const screens = screensFor(meta.can);
  const [screen, setScreen] = useState<ScreenId>(screens[0]?.id ?? "queue");
  const [counts, setCounts] = useState<Counts>(INITIAL_COUNTS);
  const countFor = (id: ScreenId) => (n: number) => setCounts((c) => (c[id] === n ? c : { ...c, [id]: n }));
  const allowed = screens.some((s) => s.id === screen);
  return (
    <MetaContext value={meta}>
    <AppShell
      badges={counts}
      can={meta.can}
      onScreen={setScreen}
      onSignOut={onSignOut}
      onTheme={onTheme}
      screen={screen}
      theme={theme}
      user={meta.user}
    >
      {allowed && screen === "queue" && <QueueScreen onCount={countFor("queue")} />}
      {allowed && screen === "proposals" && <ProposalsScreen onCount={countFor("proposals")} user={meta.user} />}
      {allowed && screen === "compliance" && <ComplianceScreen />}
      {allowed && screen === "models" && <ModelsScreen />}
    </AppShell>
    </MetaContext>
  );
}
