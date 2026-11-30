import { useEffect, useState } from "react";
import { AppShell, type Counts, INITIAL_COUNTS, type ScreenId, screensFor, type Theme } from "@/components/app-shell";
import { type SessionUser, SignIn } from "@/components/sign-in";
import { AnchoredToastProvider, ToastProvider } from "@/components/ui/toast";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Role } from "@/lib/snapshot";
import { ComplianceScreen } from "@/screens/compliance";
import { ModelsScreen } from "@/screens/models";
import { ProposalsScreen } from "@/screens/proposals";
import { QueueScreen } from "@/screens/queue";

function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      return (localStorage.getItem("sentinel-theme") as Theme) || "system";
    } catch {
      return "system";
    }
  });
  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      document.documentElement.classList.toggle("dark", theme === "dark" || (theme === "system" && mq.matches));
    apply();
    mq.addEventListener("change", apply);
    try {
      localStorage.setItem("sentinel-theme", theme);
    } catch {
      /* storage unavailable: theme still applies for this visit */
    }
    return () => mq.removeEventListener("change", apply);
  }, [theme]);
  return [theme, setTheme];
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
