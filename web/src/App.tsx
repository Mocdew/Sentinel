import { useEffect, useRef, useState } from "react";
import { AppShell, type Counts, INITIAL_COUNTS, type ScreenId, screensFor, type Theme } from "@/components/app-shell";
import { type SessionUser, SignIn } from "@/components/sign-in";
import { AnchoredToastProvider, ToastProvider } from "@/components/ui/toast";
import { TooltipProvider } from "@/components/ui/tooltip";
import { onThemeChange, readThemePref, setThemePref } from "@/design-system/theme";
import type { Role } from "@/lib/snapshot";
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

export default function App() {
  const [theme, setTheme] = useTheme();
  const [user, setUser] = useState<SessionUser | null>(null);
  const [screen, setScreen] = useState<ScreenId>("queue");
  const [counts, setCounts] = useState<Counts>(INITIAL_COUNTS);
  const countFor = (id: ScreenId) => (n: number) => setCounts((c) => (c[id] === n ? c : { ...c, [id]: n }));

  function enter(u: SessionUser) {
    setUser(u);
    setCounts(INITIAL_COUNTS);
    setScreen(screensFor(u.role)[0]?.id ?? "queue");
  }

  function switchRole(role: Role) {
    if (user) enter({ ...user, role });
  }

  return (
    <ToastProvider>
      <AnchoredToastProvider>
        <TooltipProvider>
          <div className="isolate">
            {user ? (
              <AppShell
                badges={counts}
                onRole={switchRole}
                onScreen={setScreen}
                onSignOut={() => setUser(null)}
                onTheme={setTheme}
                screen={screen}
                theme={theme}
                user={user}
              >
                {screen === "queue" && <QueueScreen onCount={countFor("queue")} user={user} />}
                {screen === "proposals" && <ProposalsScreen onCount={countFor("proposals")} user={user} />}
                {screen === "compliance" && <ComplianceScreen />}
                {screen === "models" && <ModelsScreen />}
              </AppShell>
            ) : (
              <SignIn onSignIn={enter} />
            )}
          </div>
        </TooltipProvider>
      </AnchoredToastProvider>
    </ToastProvider>
  );
}
